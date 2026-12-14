//! Linux-hosted wire adapter for the no_std reference core. No native code execution.
use std::io::{Read, Write};
use x8ta_core::{Fault, Memory, State};
const CODE: u64 = 0x420000;
const DATA: u64 = 0x500000;
const BYTES: usize = 1056;

struct Ram([u8; 256]);
impl Ram {
    fn range(&self, address: u64, bytes: u8, write: bool) -> Result<std::ops::Range<usize>, Fault> {
        let error = Fault::Address {
            address,
            bytes,
            write,
        };
        let offset = address.checked_sub(DATA).ok_or(error)?;
        if !matches!(bytes, 1 | 2 | 4 | 8) || offset > 256 - bytes as u64 {
            return Err(error);
        }
        Ok(offset as usize..offset as usize + bytes as usize)
    }
}
impl Memory for Ram {
    fn read(&mut self, address: u64, bytes: u8) -> Result<u64, Fault> {
        let range = self.range(address, bytes, false)?;
        let mut out = [0; 8];
        out[..bytes as usize].copy_from_slice(&self.0[range]);
        Ok(u64::from_le_bytes(out))
    }
    fn write(&mut self, address: u64, bytes: u8, value: u64) -> Result<(), Fault> {
        let range = self.range(address, bytes, true)?;
        self.0[range].copy_from_slice(&value.to_le_bytes()[..bytes as usize]);
        Ok(())
    }
}
fn get(buf: &[u8], offset: usize) -> u64 {
    u64::from_le_bytes(buf[offset..offset + 8].try_into().unwrap())
}
fn set(buf: &mut [u8], offset: usize, value: u64) {
    buf[offset..offset + 8].copy_from_slice(&value.to_le_bytes());
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let path = std::env::args().nth(1).ok_or("missing program file")?;
    let code = std::fs::read(path)?;
    if code.is_empty() || code.len() % 4 != 0 || code.len() > 256 {
        return Err("program length must be 1..64 words".into());
    }
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input)?;
    if input.len() % BYTES != 0 {
        return Err("truncated state record".into());
    }
    for record in input.as_chunks::<BYTES>().0 {
        let mut s = State::default();
        for i in 0..31 {
            s.x[i] = get(record, i * 8);
        }
        s.sp = get(record, 248);
        s.pc = get(record, 256);
        s.nzcv = get(record, 264) as u32;
        s.fpcr = get(record, 272) as u32;
        s.fpsr = get(record, 280) as u32;
        for i in 0..32 {
            s.vectors[i].copy_from_slice(&record[288 + i * 16..304 + i * 16]);
        }
        let mut m = Ram(record[800..].try_into()?);
        let end = CODE + code.len() as u64;
        let mut steps = 0;
        while s.pc != end {
            let offset = s.pc.checked_sub(CODE).ok_or("PC before code")?;
            if offset % 4 != 0 || offset >= code.len() as u64 || steps >= 4096 {
                return Err("bad PC or step budget".into());
            }
            let word = u32::from_le_bytes(code[offset as usize..offset as usize + 4].try_into()?);
            x8ta_core::step(&mut s, &mut m, word).map_err(|e| format!("at {:#x}: {e:?}", s.pc))?;
            steps += 1;
        }
        let mut out = [0; BYTES];
        for i in 0..31 {
            set(&mut out, i * 8, s.x[i]);
        }
        for (offset, value) in [
            (248, s.sp),
            (256, s.pc),
            (264, s.nzcv as u64),
            (272, s.fpcr as u64),
            (280, s.fpsr as u64),
        ] {
            set(&mut out, offset, value);
        }
        for i in 0..32 {
            out[288 + i * 16..304 + i * 16].copy_from_slice(&s.vectors[i]);
        }
        out[800..].copy_from_slice(&m.0);
        std::io::stdout().write_all(&out)?;
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ram_rejects_partial_cross_boundary_write() {
        let mut ram = Ram([0xa5; 256]);
        assert!(ram.write(DATA + 255, 8, 0).is_err());
        assert_eq!(ram.0, [0xa5; 256]);
        assert!(ram.read(DATA - 1, 1).is_err());
        assert!(ram.read(u64::MAX, 8).is_err());
    }
}
