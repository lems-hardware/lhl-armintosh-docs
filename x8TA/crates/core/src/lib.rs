//! Small architectural reference, not a JIT. No allocation, OS or host pointers.
#![no_std]

#[derive(Clone, Debug, PartialEq, Eq, Default)]
pub struct State {
    pub x: [u64; 31],
    pub sp: u64,
    pub pc: u64,
    pub nzcv: u32,
    pub fpcr: u32,
    pub fpsr: u32,
    pub vectors: [[u8; 16]; 32],
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Fault {
    Unsupported(u32),
    Address {
        address: u64,
        write: bool,
        bytes: u8,
    },
}

/// Implementations must perform writes completely or leave memory unchanged.
/// This initial contract models ordinary little-endian RAM only.
pub trait Memory {
    fn read(&mut self, address: u64, bytes: u8) -> Result<u64, Fault>;
    fn write(&mut self, address: u64, bytes: u8, value: u64) -> Result<(), Fault>;
}

fn reg(s: &State, n: usize, sp: bool) -> u64 {
    if n == 31 {
        if sp {
            s.sp
        } else {
            0
        }
    } else {
        s.x[n]
    }
}
fn put(s: &mut State, n: usize, value: u64, sp: bool) {
    if n == 31 {
        if sp {
            s.sp = value;
        }
    } else {
        s.x[n] = value;
    }
}
fn mask(sf: bool) -> u64 {
    if sf {
        u64::MAX
    } else {
        u32::MAX as u64
    }
}
fn signed_offset(value: u32, bits: u32) -> u64 {
    (((value << (32 - bits)) as i32 >> (32 - bits)) as i64).wrapping_mul(4) as u64
}
fn condition(cond: u32, flags: u32) -> bool {
    let n = flags & (1 << 31) != 0;
    let z = flags & (1 << 30) != 0;
    let c = flags & (1 << 29) != 0;
    let v = flags & (1 << 28) != 0;
    let base = match cond >> 1 {
        0 => z,
        1 => c,
        2 => n,
        3 => v,
        4 => c && !z,
        5 => n == v,
        6 => !z && n == v,
        _ => true,
    };
    if cond & 1 != 0 && cond != 15 {
        !base
    } else {
        base
    }
}

/// Execute one admitted instruction. On a Fault, state and memory are unchanged.
/// No interrupt, privilege, PAC, FP arithmetic or alignment-control semantics yet.
pub fn step<M: Memory>(s: &mut State, m: &mut M, w: u32) -> Result<(), Fault> {
    let sf = w >> 31 != 0;
    let rd = (w & 31) as usize;
    let rn = ((w >> 5) & 31) as usize;
    let mut next = s.pc.wrapping_add(4);
    if w == 0xd503201f { // NOP
    } else if w & 0x1f800000 == 0x12800000 {
        // MOVN/MOVZ/MOVK
        let opc = (w >> 29) & 3;
        let shift = ((w >> 21) & 3) * 16;
        if opc == 1 || (!sf && shift >= 32) {
            return Err(Fault::Unsupported(w));
        }
        let immediate = (((w >> 5) & 0xffff) as u64) << shift;
        let value = match opc {
            0 => !immediate,
            2 => immediate,
            _ => (reg(s, rd, false) & !(0xffffu64 << shift)) | immediate,
        } & mask(sf);
        put(s, rd, value, false);
    } else if w & 0x1f800000 == 0x11000000 {
        // ADD/SUB immediate
        let sub = w & (1 << 30) != 0;
        let flags = w & (1 << 29) != 0;
        let a = reg(s, rn, true) & mask(sf);
        let b = (((w >> 10) & 4095) as u64) << (if w & (1 << 22) != 0 { 12 } else { 0 });
        let result = if sub {
            a.wrapping_sub(b)
        } else {
            a.wrapping_add(b)
        } & mask(sf);
        if flags {
            let sign = if sf { 1u64 << 63 } else { 1u64 << 31 };
            let carry = if sub {
                a >= b
            } else {
                (a as u128 + b as u128) > mask(sf) as u128
            };
            let overflow = if sub {
                ((a ^ b) & (a ^ result) & sign) != 0
            } else {
                (!(a ^ b) & (a ^ result) & sign) != 0
            };
            s.nzcv = (if result & sign != 0 { 1 << 31 } else { 0 })
                | (if result == 0 { 1 << 30 } else { 0 })
                | (if carry { 1 << 29 } else { 0 })
                | (if overflow { 1 << 28 } else { 0 });
        }
        put(s, rd, result, !flags);
    } else if w & 0x7f200000 == 0x4a000000 {
        // EOR shifted register, N=0
        let rm = ((w >> 16) & 31) as usize;
        let shift = (w >> 10) & 63;
        if !sf && shift >= 32 {
            return Err(Fault::Unsupported(w));
        }
        let b = reg(s, rm, false) & mask(sf);
        let shifted = match (w >> 22) & 3 {
            0 => b << shift,
            1 => b >> shift,
            2 => {
                if sf {
                    ((b as i64) >> shift) as u64
                } else {
                    ((b as i32) >> shift) as u32 as u64
                }
            }
            _ => {
                if sf {
                    b.rotate_right(shift)
                } else {
                    (b as u32).rotate_right(shift) as u64
                }
            }
        };
        put(s, rd, (reg(s, rn, false) ^ shifted) & mask(sf), false);
    } else if w & 0x3f000000 == 0x39000000 && ((w >> 22) & 3) <= 1 {
        // STR/LDR unsigned immediate
        let bytes = 1u8 << (w >> 30);
        let address = reg(s, rn, true).wrapping_add((((w >> 10) & 4095) as u64) * bytes as u64);
        if w & (1 << 22) != 0 {
            let value = m.read(address, bytes)?;
            put(
                s,
                rd,
                value
                    & (if bytes == 8 {
                        u64::MAX
                    } else {
                        (1u64 << (bytes * 8)) - 1
                    }),
                false,
            );
        } else {
            m.write(address, bytes, reg(s, rd, false))?;
        }
    } else if w & 0x7c000000 == 0x14000000 {
        // B / BL
        next = s.pc.wrapping_add(signed_offset(w & 0x03ffffff, 26));
        if w & (1 << 31) != 0 {
            s.x[30] = s.pc.wrapping_add(4);
        }
    } else if matches!(w & 0xfffffc1f, 0xd61f0000 | 0xd63f0000 | 0xd65f0000) {
        // BR / BLR / RET: read target before writing LR for BLR X30.
        next = reg(s, rn, false);
        if w & 0xfffffc1f == 0xd63f0000 {
            s.x[30] = s.pc.wrapping_add(4);
        }
    } else if w & 0xff000010 == 0x54000000 {
        // B.cond
        if condition(w & 15, s.nzcv) {
            next = s.pc.wrapping_add(signed_offset((w >> 5) & 0x7ffff, 19));
        }
    } else if w & 0x7e000000 == 0x34000000 {
        // CBZ/CBNZ
        let zero = (reg(s, rd, false) & mask(sf)) == 0;
        if zero != (w & (1 << 24) != 0) {
            next = s.pc.wrapping_add(signed_offset((w >> 5) & 0x7ffff, 19));
        }
    } else {
        return Err(Fault::Unsupported(w));
    }
    s.pc = next;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Refuse;
    impl Memory for Refuse {
        fn read(&mut self, address: u64, bytes: u8) -> Result<u64, Fault> {
            Err(Fault::Address {
                address,
                bytes,
                write: false,
            })
        }
        fn write(&mut self, address: u64, bytes: u8, _: u64) -> Result<(), Fault> {
            Err(Fault::Address {
                address,
                bytes,
                write: true,
            })
        }
    }
    #[test]
    fn failed_load_preserves_state_and_pc() {
        let mut s = State {
            pc: 0x420000,
            ..State::default()
        };
        s.x[0] = 17;
        let before = s.clone();
        assert!(matches!(
            step(&mut s, &mut Refuse, 0xf9400020),
            Err(Fault::Address { .. })
        ));
        assert_eq!(s, before);
    }
    #[test]
    fn unsupported_preserves_state() {
        let mut s = State::default();
        let before = s.clone();
        assert_eq!(
            step(&mut s, &mut Refuse, 0xffffffff),
            Err(Fault::Unsupported(0xffffffff))
        );
        assert_eq!(s, before);
    }
    #[test]
    fn failed_store_preserves_state_and_pc() {
        let mut s = State {
            pc: 0x420000,
            ..State::default()
        };
        s.x[0] = 17;
        let before = s.clone();
        assert!(matches!(
            step(&mut s, &mut Refuse, 0xf9000020),
            Err(Fault::Address { write: true, .. })
        ));
        assert_eq!(s, before);
    }
    #[test]
    fn arithmetic_overflow_and_zero_register() {
        let mut s = State::default();
        s.x[0] = 0x7fffffffffffffff;
        step(&mut s, &mut Refuse, 0xb1000401).unwrap(); // ADDS X1,X0,#1
        assert_eq!(s.x[1], 1u64 << 63);
        assert_eq!(s.nzcv, 0x90000000);
        s.sp = 0x610000;
        step(&mut s, &mut Refuse, 0xf100043f).unwrap(); // CMP X1,#1
        assert_eq!(s.sp, 0x610000);
    }
    #[test]
    fn invalid_32bit_shift_is_rejected() {
        let mut s = State::default();
        assert!(matches!(
            step(&mut s, &mut Refuse, 0x4a008000),
            Err(Fault::Unsupported(_))
        ));
    }
}
