//! Linux-hosted wire adapter for the no_std reference core. No native code execution.
use std::io::{Read, Write};
use x8ta_core::{AtomicOp, Fault, Memory, State};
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
        if !matches!(bytes, 1 | 2 | 4 | 8 | 16) || offset > 256 - bytes as u64 {
            return Err(error);
        }
        Ok(offset as usize..offset as usize + bytes as usize)
    }
}
impl Memory for Ram {
    fn read128(&mut self, address: u64) -> Result<[u8; 16], Fault> {
        let range = self.range(address, 16, false)?;
        Ok(self.0[range].try_into().unwrap())
    }
    fn write128(&mut self, address: u64, value: [u8; 16]) -> Result<(), Fault> {
        let range = self.range(address, 16, true)?;
        self.0[range].copy_from_slice(&value);
        Ok(())
    }
    fn atomic(&mut self, address: u64, bytes: u8, op: AtomicOp, value: u64) -> Result<u64, Fault> {
        self.range(address, bytes, true)?;
        let old = self.read(address, bytes)?;
        let mask = if bytes == 8 {
            u64::MAX
        } else {
            u32::MAX as u64
        };
        let replacement = match op {
            AtomicOp::Add => old.wrapping_add(value) & mask,
            AtomicOp::Swap => value & mask,
            AtomicOp::CompareSwap { expected } => {
                if old == expected & mask {
                    value & mask
                } else {
                    old
                }
            }
        };
        self.write(address, bytes, replacement)?;
        Ok(old)
    }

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
    let args: Vec<String> = std::env::args().collect();
    let path = args.get(1).ok_or("missing program file")?;
    let exit_records = args.get(2).map(String::as_str) == Some("--budget");
    let limit: u64 = if exit_records {
        if args.len() != 4 {
            return Err("expected program --budget N".into());
        }
        args[3].parse()?
    } else {
        if args.len() != 2 {
            return Err("unexpected arguments".into());
        }
        4096
    };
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
        let mut status: u32 = 0;
        while s.pc != end {
            let offset = s.pc.checked_sub(CODE);
            if offset.is_none_or(|o| o % 4 != 0 || o >= code.len() as u64) {
                status = 4;
                break;
            }
            if steps >= limit {
                status = 3;
                break;
            }
            let offset = offset.unwrap() as usize;
            let word = u32::from_le_bytes(code[offset..offset + 4].try_into()?);
            if let Err(error) = x8ta_core::step(&mut s, &mut m, word) {
                status = match error {
                    Fault::Address { .. } => 2,
                    Fault::Unsupported(_) => 1,
                };
                break;
            }
            steps += 1;
        }
        if status != 0 && !exit_records {
            return Err(format!("at {:#x}: exit status {status}", s.pc).into());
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
        if exit_records {
            std::io::stdout().write_all(&status.to_le_bytes())?;
        }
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
