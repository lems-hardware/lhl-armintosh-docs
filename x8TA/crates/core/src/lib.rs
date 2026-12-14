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
#[derive(Clone, Copy, Debug)]
pub enum AtomicOp {
    Add,
    Swap,
    CompareSwap { expected: u64 },
}

pub trait Memory {
    fn read(&mut self, address: u64, bytes: u8) -> Result<u64, Fault>;
    fn write(&mut self, address: u64, bytes: u8, value: u64) -> Result<(), Fault>;
    /// Optional all-or-nothing ordinary-RAM operations. Unsupported backends
    /// reject before modifying memory. Implementations supply synchronization.
    fn read128(&mut self, address: u64) -> Result<[u8; 16], Fault> {
        Err(Fault::Address {
            address,
            write: false,
            bytes: 16,
        })
    }
    fn write128(&mut self, address: u64, _value: [u8; 16]) -> Result<(), Fault> {
        Err(Fault::Address {
            address,
            write: true,
            bytes: 16,
        })
    }
    fn atomic(
        &mut self,
        address: u64,
        bytes: u8,
        _op: AtomicOp,
        _value: u64,
    ) -> Result<u64, Fault> {
        Err(Fault::Address {
            address,
            write: true,
            bytes,
        })
    }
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
/// Integer SIMD and naturally aligned ordinary-RAM atomics are admitted.
/// No interrupt, privilege, PAC, FP arithmetic or system alignment-control semantics.
pub fn step<M: Memory>(s: &mut State, m: &mut M, w: u32) -> Result<(), Fault> {
    let sf = w >> 31 != 0;
    let rd = (w & 31) as usize;
    let rn = ((w >> 5) & 31) as usize;
    let mut next = s.pc.wrapping_add(4);
    let simd_arith = w & 0xbf20fc00;
    let simd_logic = w & 0xbfe0fc00;
    let vector_mem = w & 0xffc00000;
    let ordered = w & 0x3ffffc00;
    let lse = w & 0x3f20fc00;
    let cas = w & 0x3fa07c00 == 0x08a07c00 && w >> 30 >= 2;
    if matches!(simd_arith, 0x0e208400 | 0x2e208400) {
        let bytes = if w & (1 << 30) != 0 { 16 } else { 8 };
        let lane = 1usize << ((w >> 22) & 3);
        if bytes == 8 && lane == 8 {
            return Err(Fault::Unsupported(w));
        }
        let a = s.vectors[rn];
        let b = s.vectors[((w >> 16) & 31) as usize];
        let mut result = [0u8; 16];
        for at in (0..bytes).step_by(lane) {
            let mut av = [0u8; 8];
            let mut bv = [0u8; 8];
            av[..lane].copy_from_slice(&a[at..at + lane]);
            bv[..lane].copy_from_slice(&b[at..at + lane]);
            let a = u64::from_le_bytes(av);
            let b = u64::from_le_bytes(bv);
            let value = if simd_arith == 0x2e208400 {
                a.wrapping_sub(b)
            } else {
                a.wrapping_add(b)
            };
            result[at..at + lane].copy_from_slice(&value.to_le_bytes()[..lane]);
        }
        s.vectors[rd] = result;
    } else if matches!(simd_logic, 0x0e201c00 | 0x0ea01c00 | 0x2e201c00) {
        let bytes = if w & (1 << 30) != 0 { 16 } else { 8 };
        let a = s.vectors[rn];
        let b = s.vectors[((w >> 16) & 31) as usize];
        let mut result = [0u8; 16];
        for at in 0..bytes {
            result[at] = match simd_logic {
                0x0e201c00 => a[at] & b[at],
                0x0ea01c00 => a[at] | b[at],
                _ => a[at] ^ b[at],
            };
        }
        s.vectors[rd] = result;
    } else if matches!(
        vector_mem,
        0x3dc00000 | 0x3d800000 | 0xfd400000 | 0xfd000000
    ) {
        let bytes = if vector_mem >> 24 == 0x3d { 16 } else { 8 };
        let address = reg(s, rn, true).wrapping_add(((w >> 10) & 4095) as u64 * bytes);
        if w & (1 << 22) != 0 {
            let value = if bytes == 16 {
                m.read128(address)?
            } else {
                let mut v = [0u8; 16];
                v[..8].copy_from_slice(&m.read(address, 8)?.to_le_bytes());
                v
            };
            s.vectors[rd] = value;
        } else if bytes == 16 {
            m.write128(address, s.vectors[rd])?;
        } else {
            m.write(
                address,
                8,
                u64::from_le_bytes(s.vectors[rd][..8].try_into().unwrap()),
            )?;
        }
    } else if matches!(ordered, 0x08dffc00 | 0x089ffc00)
        || (w >> 30 >= 2 && matches!(lse, 0x38200000 | 0x38208000))
        || cas
    {
        let bytes = 1u8 << (w >> 30);
        let address = reg(s, rn, true);
        let acquire_load = ordered == 0x08dffc00;
        if address & (bytes as u64 - 1) != 0 {
            return Err(Fault::Address {
                address,
                bytes,
                write: !acquire_load,
            });
        }
        if acquire_load {
            let value = m.read(address, bytes)?;
            put(s, rd, value, false);
        } else if ordered == 0x089ffc00 {
            m.write(address, bytes, reg(s, rd, false))?;
        } else {
            let rs = ((w >> 16) & 31) as usize;
            let value = reg(s, if cas { rd } else { rs }, false);
            let op = if cas {
                AtomicOp::CompareSwap {
                    expected: reg(s, rs, false),
                }
            } else if lse == 0x38200000 {
                AtomicOp::Add
            } else {
                AtomicOp::Swap
            };
            let old = m.atomic(address, bytes, op, value)?;
            put(s, if cas { rs } else { rd }, old, false);
        }
    } else if matches!(w, 0xd5033bbf | 0xd50339bf | 0xd5033abf) {
        // Single-threaded architectural reference; host adapters own ordering.
    } else if w == 0xd503201f { // NOP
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
    } else if w & 0x1f800000 == 0x11000000 || w & 0x1f200000 == 0x0b000000 {
        // ADD/SUB immediate
        let sub = w & (1 << 30) != 0;
        let flags = w & (1 << 29) != 0;
        let immediate = w & 0x1f800000 == 0x11000000;
        let a = reg(s, rn, immediate) & mask(sf);
        let b = if immediate {
            (((w >> 10) & 4095) as u64) << (if w & (1 << 22) != 0 { 12 } else { 0 })
        } else {
            let shift = (w >> 10) & 63;
            let kind = (w >> 22) & 3;
            if kind == 3 || (!sf && shift >= 32) {
                return Err(Fault::Unsupported(w));
            }
            let value = reg(s, ((w >> 16) & 31) as usize, false) & mask(sf);
            match kind {
                0 => value << shift,
                1 => value >> shift,
                _ => {
                    if sf {
                        ((value as i64) >> shift) as u64
                    } else {
                        ((value as i32) >> shift) as u32 as u64
                    }
                }
            }
        } & mask(sf);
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
        put(s, rd, result, immediate && !flags);
    } else if w & 0x1f000000 == 0x0a000000 || w & 0x1f000000 == 0x12000000 {
        let immediate = w & 0x1f000000 == 0x12000000;
        let opc = (w >> 29) & 3;
        let a = reg(s, rn, false) & mask(sf);
        let b = if immediate {
            let n = (w >> 22) & 1;
            let imms = (w >> 10) & 63;
            let immr = (w >> 16) & 63;
            let encoded = (n << 6) | (!imms & 63);
            if encoded < 2 || (!sf && n != 0) {
                return Err(Fault::Unsupported(w));
            }
            let length = 31 - encoded.leading_zeros();
            let element = 1u32 << length;
            let levels = element - 1;
            let ones = imms & levels;
            let rotate = immr & levels;
            if element > (if sf { 64 } else { 32 }) || ones == levels {
                return Err(Fault::Unsupported(w));
            }
            let bits = (1u64 << (ones + 1)) - 1;
            let element_mask = if element == 64 {
                u64::MAX
            } else {
                (1u64 << element) - 1
            };
            let bits = if rotate == 0 {
                bits
            } else {
                ((bits >> rotate) | (bits << (element - rotate))) & element_mask
            };
            let mut result = 0;
            let mut at = 0;
            while at < (if sf { 64 } else { 32 }) {
                result |= bits << at;
                at += element;
            }
            result
        } else {
            let shift = (w >> 10) & 63;
            if w & (1 << 21) != 0 || (!sf && shift >= 32) {
                return Err(Fault::Unsupported(w));
            }
            let value = reg(s, ((w >> 16) & 31) as usize, false) & mask(sf);
            match (w >> 22) & 3 {
                0 => value << shift,
                1 => value >> shift,
                2 => {
                    if sf {
                        ((value as i64) >> shift) as u64
                    } else {
                        ((value as i32) >> shift) as u32 as u64
                    }
                }
                _ => {
                    if sf {
                        value.rotate_right(shift)
                    } else {
                        (value as u32).rotate_right(shift) as u64
                    }
                }
            }
        } & mask(sf);
        let value = match opc {
            0 | 3 => a & b,
            1 => a | b,
            _ => a ^ b,
        };
        if opc == 3 {
            s.nzcv = (if value & (if sf { 1 << 63 } else { 1 << 31 }) != 0 {
                1 << 31
            } else {
                0
            }) | (if value == 0 { 1 << 30 } else { 0 });
        }
        put(s, rd, value, immediate && opc != 3);
    } else if w & 0x1f000000 == 0x10000000 {
        let encoded = (((w >> 5) & 0x7ffff) << 2) | ((w >> 29) & 3);
        let delta = ((encoded << 11) as i32 >> 11) as i64 as u64;
        let value = if w >> 31 != 0 {
            (s.pc & !4095).wrapping_add(delta.wrapping_mul(4096))
        } else {
            s.pc.wrapping_add(delta)
        };
        put(s, rd, value, false);
    } else if w & 0x7fe00c00 == 0x1a800000 {
        let selected = if condition((w >> 12) & 15, s.nzcv) {
            rn
        } else {
            ((w >> 16) & 31) as usize
        };
        put(s, rd, reg(s, selected, false) & mask(sf), false);
    } else if (w & 0x3f000000 == 0x39000000 || w & 0x3f200c00 == 0x38200800) && ((w >> 22) & 3) <= 1
    {
        // STR/LDR unsigned immediate
        let bytes = 1u8 << (w >> 30);
        let offset = if w & 0x3f200c00 == 0x38200800 {
            let option = (w >> 13) & 7;
            let value = reg(s, ((w >> 16) & 31) as usize, false);
            let extended = match option {
                2 => value as u32 as u64,
                3 | 7 => value,
                6 => value as i32 as i64 as u64,
                _ => return Err(Fault::Unsupported(w)),
            };
            extended.wrapping_shl(if w & (1 << 12) != 0 { w >> 30 } else { 0 })
        } else {
            (((w >> 10) & 4095) as u64) * bytes as u64
        };
        let address = reg(s, rn, true).wrapping_add(offset);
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
    #[test]
    fn refused_vector_and_atomic_accesses_preserve_state() {
        for word in [0x3dc00280, 0x3d800280, 0xf8e10280, 0xc8e1fe80] {
            let mut s = State::default();
            s.x[20] = 0x500000;
            s.x[1] = 99;
            s.pc = 0x420000;
            s.vectors[0] = [0xff; 16];
            let before = s.clone();
            assert!(matches!(
                step(&mut s, &mut Refuse, word),
                Err(Fault::Address { .. })
            ));
            assert_eq!(s, before);
        }
    }
    #[test]
    fn integer_simd_wraps_per_lane_and_clears_upper_half() {
        let mut s = State::default();
        s.vectors[1] = [0xff; 16];
        s.vectors[2] = [1; 16];
        s.nzcv = 0xf0000000;
        step(&mut s, &mut Refuse, 0x0e228420).unwrap(); // ADD V0.8B,V1.8B,V2.8B
        assert_eq!(s.vectors[0], [0; 16]);
        assert_eq!(s.nzcv, 0xf0000000);
        step(&mut s, &mut Refuse, 0x4e628420).unwrap(); // ADD V0.8H,V1.8H,V2.8H
        assert_eq!(
            s.vectors[0],
            [0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1]
        );
    }
}
