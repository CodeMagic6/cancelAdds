r"""按原压缩方式重写 APK，只替换指定条目。

用法：
  python repack_apk.py --src in.apk --out out.apk \
      --replace classes29.dex=D:\w\classes29.dex \
      --replace lib/arm64-v8a/libbili.so=D:\w\libbili.so
"""

import argparse
import os
import zipfile


def parse_replacements(items):
    result = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"bad --replace value: {item}")
        name, path = item.split("=", 1)
        if not os.path.isfile(path):
            raise SystemExit(f"missing replacement file: {path}")
        result[name] = path
    return result


def main():
    ap = argparse.ArgumentParser(description="Repack an APK replacing selected entries")
    ap.add_argument("--src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--replace", action="append", metavar="ENTRY=PATH")
    args = ap.parse_args()

    replacements = parse_replacements(args.replace)
    blobs = {}
    for name, path in replacements.items():
        with open(path, "rb") as f:
            blobs[name] = f.read()
        print(f"replace {name} <- {path} ({len(blobs[name])} bytes)")

    out_dir = os.path.dirname(os.path.abspath(args.out))
    os.makedirs(out_dir, exist_ok=True)

    src = zipfile.ZipFile(args.src, "r")
    names = {i.filename for i in src.infolist()}
    for name in blobs:
        if name not in names:
            raise SystemExit(f"entry not present in apk: {name}")

    with zipfile.ZipFile(args.out, "w", allowZip64=True) as dst:
        for info in src.infolist():
            data = blobs.get(info.filename)
            if data is None:
                data = src.read(info.filename)
            zi = zipfile.ZipInfo(info.filename, date_time=info.date_time)
            zi.compress_type = info.compress_type
            zi.external_attr = info.external_attr
            zi.internal_attr = info.internal_attr
            zi.create_system = info.create_system
            zi.comment = info.comment
            dst.writestr(zi, data)
    src.close()

    print("written", args.out, os.path.getsize(args.out))


if __name__ == "__main__":
    main()
