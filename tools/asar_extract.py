"""极简 asar 解包（只读，用来查看雷神客户端的 JS 逻辑）。"""
import json
import os
import struct
import sys


def read_header(f) -> tuple[dict, int]:
    """asar = Pickle 头 + JSON 目录 + 文件数据。这里靠 raw_decode 找 JSON 的真实长度。"""
    f.seek(0)
    head = f.read(64)
    start = head.find(b'{"files"')
    if start < 0:
        raise RuntimeError("不是标准 asar（找不到目录 JSON）")
    f.seek(start)
    raw = f.read()
    text = raw.decode("utf-8", "ignore")
    header, consumed = json.JSONDecoder().raw_decode(text)
    return header, start + len(text[:consumed].encode("utf-8"))


def walk(node, prefix=""):
    for name, meta in node.get("files", {}).items():
        path = f"{prefix}{name}"
        if "files" in meta:
            yield from walk(meta, path + "/")
        else:
            yield path, meta


def main(asar_path: str, out_dir: str, only: str = ""):
    with open(asar_path, "rb") as f:
        header, base = read_header(f)
        count = 0
        for path, meta in walk(header):
            if only and only not in path:
                continue
            if meta.get("unpacked"):
                continue
            target = os.path.join(out_dir, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            f.seek(base + int(meta["offset"]))
            with open(target, "wb") as g:
                g.write(f.read(int(meta["size"])))
            count += 1
    print("extracted", count, "files ->", out_dir)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
