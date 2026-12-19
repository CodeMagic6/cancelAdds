"""在 arm64 .so 中定位 "mov w0, wzr; bl exit@plt" 形态的自杀序列，并给出改跳转的补丁值。

用法：
  python find_kill_sequence.py libbili.so
  python find_kill_sequence.py libbili.so --plt 0x8340 --patch 0x8ee0=0x8ed4

无 --plt 时，把每个 bl 目标都当作候选 PLT 桩打印出来人工确认。
"""

import argparse
import struct

from capstone import CS_ARCH_ARM64, CS_MODE_ARM, Cs


def disasm(data, start, size):
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    return list(md.disasm(data[start:start + size], start))


def b_encoding(src, target):
    imm = (target - src) // 4
    if not (-(1 << 25) <= imm < (1 << 25)):
        raise SystemExit("branch out of range")
    return 0x14000000 | (imm & 0x3FFFFFF)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("so")
    ap.add_argument("--plt", help="假定为 exit@plt 的目标地址，例如 0x8340")
    ap.add_argument("--patch", help="锚点=出口，例如 0x8ee0=0x8ed4")
    args = ap.parse_args()

    data = open(args.so, "rb").read()

    if args.patch:
        anchor, target = (int(x, 16) for x in args.patch.split("="))
        word = b_encoding(anchor, target)
        print(f"anchor {hex(anchor)} bytes {data[anchor:anchor + 4].hex()}")
        print(f"patch  {hex(anchor)} -> {hex(target)}  word {hex(word)}  bytes {struct.pack('<I', word).hex()}")
        return

    plt = int(args.plt, 16) if args.plt else None
    hits = 0
    for ins in disasm(data, 0, len(data)):
        if ins.mnemonic != "bl":
            continue
        if plt is not None and ins.op_str != f"#0x{plt:x}":
            continue
        if plt is None:
            print(f"{hex(ins.address)}: bl {ins.op_str}")
            hits += 1
            if hits > 60:
                print("... 输出过多，请用 --plt 指定目标")
                return
            continue
        # 命中 exit 调用点，打印前 12 条以确认是 mov w0, wzr / 校验 / sleep
        base = ins.address - 48
        print(f"=== call site {hex(ins.address)} ===")
        for ins in disasm(data, base, 80):
            print(f"{hex(ins.address)}: {ins.mnemonic:<8}{ins.op_str}")


if __name__ == "__main__":
    main()
