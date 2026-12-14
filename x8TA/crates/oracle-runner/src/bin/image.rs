//! Hosted image adapter for the same allocation-free reference semantics.
use std::io::{Read, Write};
use x8ta_core::{AtomicOp, Fault, Memory, State};
struct Ram {
    base: u64,
    bytes: Vec<u8>,
    permissions: Vec<u8>,
}
impl Ram {
    fn range(&self, address: u64, bytes: u8, permission: u8) -> Result<usize, Fault> {
        let fault = Fault::Address {
            address,
            bytes,
            write: permission == 2,
        };
        let offset = address.checked_sub(self.base).ok_or(fault)?;
        if bytes == 0
            || offset > self.bytes.len() as u64
            || bytes as u64 > self.bytes.len() as u64 - offset
        {
            return Err(fault);
        }
        let first = offset as usize / 4096;
        let last = (offset as usize + bytes as usize - 1) / 4096;
        if self.permissions[first..=last]
            .iter()
            .any(|p| p & permission != permission)
        {
            return Err(fault);
        }
        Ok(offset as usize)
    }
}
impl Memory for Ram {
    fn read128(&mut self, address: u64) -> Result<[u8; 16], Fault> {
        let at = self.range(address, 16, 1)?;
        Ok(self.bytes[at..at + 16].try_into().unwrap())
    }
    fn write128(&mut self, address: u64, value: [u8; 16]) -> Result<(), Fault> {
        let at = self.range(address, 16, 2)?;
        self.bytes[at..at + 16].copy_from_slice(&value);
        Ok(())
    }
    fn atomic(&mut self, address: u64, bytes: u8, op: AtomicOp, value: u64) -> Result<u64, Fault> {
        self.range(address, bytes, 3)?;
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
        let at = self.range(address, bytes, 1)?;
        let mut out = [0u8; 8];
        out[..bytes as usize].copy_from_slice(&self.bytes[at..at + bytes as usize]);
        Ok(u64::from_le_bytes(out))
    }
    fn write(&mut self, address: u64, bytes: u8, value: u64) -> Result<(), Fault> {
        let at = self.range(address, bytes, 2)?;
        self.bytes[at..at + bytes as usize].copy_from_slice(&value.to_le_bytes()[..bytes as usize]);
        Ok(())
    }
}
fn get(b: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(b[at..at + 8].try_into().unwrap())
}
fn put(b: &mut [u8], at: usize, value: u64) {
    b[at..at + 8].copy_from_slice(&value.to_le_bytes());
}
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = Vec::new();
    std::io::stdin().read_to_end(&mut input)?;
    if input.len() < 832 {
        return Err("truncated image".into());
    }
    let base = get(&input, 0);
    let size = usize::try_from(get(&input, 8))?;
    let stop = get(&input, 16);
    let mut budget = get(&input, 24);
    if size == 0
        || size > 64 * 1024 * 1024
        || size % 4096 != 0
        || input.len() != 32 + 800 + size + size / 4096
    {
        return Err("invalid image size".into());
    }
    let record = &input[32..832];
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
    let mut m = Ram {
        base,
        bytes: input[832..832 + size].to_vec(),
        permissions: input[832 + size..].to_vec(),
    };
    let mut status = 0u32;
    while s.pc != stop {
        let at = if s.pc % 4 != 0 {
            None
        } else {
            m.range(s.pc, 4, 4).ok()
        };
        let Some(at) = at else {
            status = 4;
            break;
        };
        if budget == 0 {
            status = 3;
            break;
        }
        let word = u32::from_le_bytes(m.bytes[at..at + 4].try_into()?);
        if let Err(fault) = x8ta_core::step(&mut s, &mut m, word) {
            status = match fault {
                Fault::Unsupported(_) => 1,
                Fault::Address { .. } => 2,
            };
            break;
        }
        budget -= 1;
    }
    let mut out = [0u8; 800];
    for i in 0..31 {
        put(&mut out, i * 8, s.x[i]);
    }
    for (at, value) in [
        (248, s.sp),
        (256, s.pc),
        (264, s.nzcv as u64),
        (272, s.fpcr as u64),
        (280, s.fpsr as u64),
    ] {
        put(&mut out, at, value);
    }
    for i in 0..32 {
        out[288 + i * 16..304 + i * 16].copy_from_slice(&s.vectors[i]);
    }
    let mut stdout = std::io::stdout().lock();
    stdout.write_all(&status.to_le_bytes())?;
    stdout.write_all(&budget.to_le_bytes())?;
    stdout.write_all(&out)?;
    stdout.write_all(&m.bytes)?;
    Ok(())
}
