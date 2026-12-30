#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""卷丝专用多平台直达链接生成器（命令行 + 可导入模块）

用法示例：
  python report_link_cli.py --platform bili --id BV17x411w7KC
  python report_link_cli.py --platform xhs --id 69d92381000000001e00eb38
  python report_link_cli.py --platform dy --object-id 7718412455517907621 --owner-id 69967712927
  python report_link_cli.py --platform douban --group-id 759762 --topic-id 508802414
  python report_link_cli.py --input lines.txt --output links.csv
  python report_link_cli.py --selftest

输入文件每行一条，只需粘贴链接即可自动提取 ID：
  B站视频链接、小红书笔记完整链接、抖音作品完整链接（可附加作者链接）、
  豆瓣「小组链接 + 帖子链接」（空格或逗号隔开）；也兼容已有 scheme 链接与裸 ID。
"""

import argparse
import csv
import re
import sys
from urllib.parse import parse_qs, quote, unquote, urlparse

# 现行（51 位）B站 BV/AV 算法常量，支持 15 位 avid；旧 6 位算法已失效
XOR_CODE = 23442827791579
MAX_AID = 1 << 51
MASK_CODE = MAX_AID - 1
BASE = 58
ALPHABET = "FcwAPNKTMug3GV5Lj7EJnHpWsx4tb8haYeviqBz6rkCy12mUSDQX9RdoZf"
ENC_MAP = (8, 7, 0, 5, 1, 3, 2, 4, 6)
DEC_MAP = tuple(reversed(ENC_MAP))

PLATFORM_NAMES = {"bili": "B站", "xhs": "小红书", "dy": "抖音", "douban": "豆瓣"}


def av2bv(aid: int | str) -> str:
    """AV 数字号 -> BV 号（支持 15 位 avid）"""
    a = int(str(aid).strip().lower().removeprefix("av"))
    if not 0 < a < MAX_AID:
        raise ValueError(f"AV 号需为 1 ~ {MAX_AID - 1} 之间的整数")
    tmp = (a | MAX_AID) ^ XOR_CODE
    chars = [""] * 9
    for i in ENC_MAP:
        tmp, rem = divmod(tmp, BASE)
        chars[i] = ALPHABET[rem]
    return "BV1" + "".join(chars)


def bv2av(bvid: str) -> int:
    """BV 号 -> AV 数字号（BV 前缀大小写不敏感，后 10 位严格区分大小写）"""
    bv = bvid.strip()
    if bv[:2].lower() == "bv":
        bv = "BV" + bv[2:]
    if re.fullmatch(r"[0-9A-Za-z]{10}", bv):
        bv = "BV" + bv
    if not re.fullmatch(r"BV1[0-9A-Za-z]{9}", bv):
        raise ValueError("BV 号格式不正确（应为 BV1 + 9 位字符，大小写敏感）")
    arr = list(bv)
    arr[3], arr[9] = arr[9], arr[3]
    arr[4], arr[7] = arr[7], arr[4]
    tmp = 0
    for ch in arr[3:]:
        idx = ALPHABET.find(ch)
        if idx < 0:
            raise ValueError(f"BV 号含非法字符：{ch}")
        tmp = tmp * BASE + idx
    return (tmp & MASK_CODE) ^ XOR_CODE


def bili_link(avid: int | str) -> str:
    return "https://www.bilibili.com/appeal?avid=" + str(avid).strip()


def xhs_link(note_id: str, report_source="note_detail_r10", report_type="note",
             theme_type="default", is_unicom_king="false") -> str:
    q = quote
    return (f"xhsdiscover://rn/kuri/reportV4?report_source={q(report_source)}"
            f"&report_source_id={q(note_id)}&report_type={q(report_type)}"
            f"&report_target_id={q(note_id)}&themeType={q(theme_type)}"
            f"&isUnicomKing={q(is_unicom_king)}")


def dy_link(object_id: str, sec_owner_id: str = "", report_type: str = "images") -> str:
    inner = (f"https://aweme.snssdk.com/falcon/douyin_falcon/report/?report_type={report_type}"
             f"&object_id={object_id}&enter_from=aweme_reflow&hide_nav_bar=1&should_full_screen=1")
    if sec_owner_id:
        inner += f"&sec_owner_id={sec_owner_id}"
    return ("snssdk1128://webview?refer=web&from=web_code_link&url=" + quote(inner, safe="")
            + "&hide_nav_bar=1&should_full_screen=1"
            + "&launch_h5_method=click_wap_rf_video_report&enter_from=aweme_reflow")


def douban_link(group_id: str, topic_id: str) -> str:
    return f"douban://douban.com/group/{group_id}/report?topic_id={topic_id}&type=topic"


def find_bili_id(text: str) -> tuple[str, int]:
    """从 BV 号 / av 号 / 视频链接中提取 (BV, avid)"""
    s = text.strip()
    m = re.search(r"(BV1[0-9A-Za-z]{9})", s)
    if m:
        bv = m.group(1)
        return bv, bv2av(bv)
    m = re.search(r"(?:^|[^0-9A-Za-z])(?:av|AV)(\d{1,15})(?:[^0-9]|$)", s)
    if not m:
        m = re.search(r"[?&](?:aid|avid)=(\d{1,15})", s)
    if not m and re.fullmatch(r"\d{1,15}", s):
        m = re.match(r"(\d{1,15})", s)
    if not m:
        raise ValueError("未识别到 BV / AV 号（b23.tv 短链需先展开）")
    avid = int(m.group(1))
    return av2bv(avid), avid


def parse_line(raw: str) -> dict:
    """解析单行输入并返回 {platform, params, link}"""
    s = raw.strip()
    if not s:
        raise ValueError("空行")
    force = None
    pm = re.match(r"^(bili|bilibili|xhs|xiaohongshu|dy|douyin|douban)\s*[:：](?!//)\s*(.+)$", s, re.I)
    if pm:
        k = pm.group(1).lower()
        force = ("bili" if k.startswith("bili") else
                 "xhs" if k in ("xhs", "xiaohongshu") else
                 "dy" if k in ("dy", "douyin") else "douban")
        s = pm.group(2).strip()
    parts = [p for p in re.split(r"[,，、\t|;； ]+", s) if p]
    first = parts[0]

    if re.search(r"b23\.tv|xhslink\.com|v\.douyin\.com", s, re.I):
        raise ValueError("检测到短链：请先在微信打开并点「…」→「复制链接」，粘贴完整链接")

    if re.match(r"^xhsdiscover://", first, re.I):
        q = parse_qs(urlparse(first).query)
        note = (q.get("report_source_id") or [""])[0].lower()
        if not re.fullmatch(r"[0-9a-f]{24}", note):
            raise ValueError("小红书 scheme 缺少 24 位 report_source_id")
        return {"platform": "xhs", "params": f"note_id={note}", "link": xhs_link(note)}

    if re.match(r"^snssdk1128://", first, re.I):
        q = parse_qs(urlparse(first).query)
        inner_url = (q.get("url") or [""])[0]
        iq = parse_qs(urlparse(unquote(inner_url)).query)
        obj = (iq.get("object_id") or [""])[0]
        owner = (iq.get("sec_owner_id") or [""])[0]
        rtype = (iq.get("report_type") or ["images"])[0]
        if not obj:
            raise ValueError("抖音 scheme 缺少 object_id")
        return {"platform": "dy", "params": f"object_id={obj}" + (f", owner={owner}" if owner else ""),
                "link": dy_link(obj, owner, rtype)}

    if re.match(r"^douban://", first, re.I):
        m = re.search(r"douban://douban\.com/group/(\d+)/report\?topic_id=(\d+)", first)
        if not m:
            raise ValueError("豆瓣 scheme 格式不符")
        return {"platform": "douban", "params": f"group={m.group(1)}, topic={m.group(2)}",
                "link": douban_link(m.group(1), m.group(2))}

    is_bili = bool(re.search(r"bilibili\.com", s, re.I)) or bool(re.fullmatch(r"BV1[0-9A-Za-z]{9}", s))
    is_xhs = bool(re.search(r"xiaohongshu\.com", s, re.I)) or bool(re.search(r"[0-9a-fA-F]{24}", s, re.I))
    is_dy = bool(re.search(r"douyin\.com|iesdouyin\.com", s, re.I)) or bool(re.search(r"\b\d{19}\b", s))
    is_douban = bool(re.search(r"douban\.com", s, re.I))
    hits = sum([is_bili, is_xhs, is_dy, is_douban])

    if force == "bili" or (not force and is_bili and hits == 1):
        bv, avid = find_bili_id(s)
        return {"platform": "bili", "params": f"BV={bv}, av={avid}", "link": bili_link(avid)}
    if force == "xhs" or (not force and is_xhs and hits == 1):
        m = re.search(r"[0-9a-fA-F]{24}", s, re.I)
        if not m:
            raise ValueError("未找到 24 位笔记 ID，请粘贴微信内「…」→「复制链接」得到的完整链接")
        note = m.group(0).lower()
        return {"platform": "xhs", "params": f"note_id={note}", "link": xhs_link(note)}
    if force == "dy" or (not force and is_dy and hits == 1):
        work = next((p for p in parts if re.search(r"/video/|object_id=|aweme_id=|\b\d{19}\b", p, re.I)), first)
        other = next((p for p in parts if p != work), "")
        m = (re.search(r"/video/(\d{8,25})", work)
             or re.search(r"[?&](?:object_id|aweme_id)=(\d{8,25})", work)
             or re.search(r"\b(\d{19})\b", work))
        if not m:
            raise ValueError("抖音链接中未找到作品 ID")
        obj = m.group(1)
        owner_m = (re.search(r"(?:sec_owner_id|owner_id|uid|user_id)=(\d{5,25})", other)
                   or re.search(r"\b(\d{6,25})\b", other)
                   or re.search(r"sec_owner_id=(\d{5,25})", work))
        owner = owner_m.group(1) if owner_m else ""
        return {"platform": "dy", "params": f"object_id={obj}" + (f", owner={owner}" if owner else ""),
                "link": dy_link(obj, owner)}
    if force == "douban" or (not force and is_douban):
        g = (re.search(r"/group/(\d+)", s) or [None, ""])[1]
        t = (re.search(r"/topic/(\d+)", s) or re.search(r"[?&]topic_id=(\d+)", s) or [None, ""])[1]
        if not (g and t):
            raise ValueError("豆瓣需要同时粘贴「小组链接 + 帖子链接」（空格或逗号隔开）")
        return {"platform": "douban", "params": f"group={g}, topic={t}", "link": douban_link(g, t)}

    # 兼容裸 ID 输入
    if len(parts) == 1 and re.fullmatch(r"(?:BV1[0-9A-Za-z]{9}|1[0-9A-Za-z]{9}|av\d{1,15}|\d{1,15})", first, re.I):
        if force in (None, "bili"):
            bv, avid = find_bili_id(first)
            return {"platform": "bili", "params": f"BV={bv}, av={avid}", "link": bili_link(avid)}
    if re.fullmatch(r"[0-9a-fA-F]{24}", first, re.I) and force in (None, "xhs"):
        note = first.lower()
        return {"platform": "xhs", "params": f"note_id={note}", "link": xhs_link(note)}
    if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
        if force == "douban" or (force is None and int(parts[0]) < 100_000_000_000):
            return {"platform": "douban", "params": f"group={parts[0]}, topic={parts[1]}",
                    "link": douban_link(parts[0], parts[1])}
        if force in (None, "dy"):
            return {"platform": "dy", "params": f"object_id={parts[0]}, owner={parts[1]}",
                    "link": dy_link(parts[0], parts[1])}
    if len(parts) == 1 and re.fullmatch(r"\d{8,25}", parts[0]) and force in (None, "dy"):
        return {"platform": "dy", "params": f"object_id={parts[0]}, owner=(未填)",
                "link": dy_link(parts[0], "")}
    raise ValueError("请粘贴完整链接：B站视频 / 小红书笔记 / 抖音作品 / 豆瓣「小组链接+帖子链接」")


def selftest() -> bool:
    cases = [
        (170001, "BV17x411w7KC"), (1054803170, "BV1mH4y1u7UA"),
        (111298867365120, "BV1L9Uoa9EUx"), (455017605, "BV1Q541167Qg"),
        (1004871019, "BV16x4y1H7M1"),
    ]
    ok = all(av2bv(a) == b and bv2av(b) == a for a, b in cases)
    samples = [
        (bili_link(170001), "https://www.bilibili.com/appeal?avid=170001"),
        (xhs_link("69d92381000000001e00eb38"),
         "xhsdiscover://rn/kuri/reportV4?report_source=note_detail_r10&report_source_id=69d92381000000001e00eb38"
         "&report_type=note&report_target_id=69d92381000000001e00eb38&themeType=default&isUnicomKing=false"),
        (dy_link("7718412455517907621", "69967712927"),
         "snssdk1128://webview?refer=web&from=web_code_link&url=https%3A%2F%2Faweme.snssdk.com%2Ffalcon%2Fdouyin_falcon"
         "%2Freport%2F%3Freport_type%3Dimages%26object_id%3D7718412455517907621%26enter_from%3Daweme_reflow"
         "%26hide_nav_bar%3D1%26should_full_screen%3D1%26sec_owner_id%3D69967712927&hide_nav_bar=1"
         "&should_full_screen=1&launch_h5_method=click_wap_rf_video_report&enter_from=aweme_reflow"),
        (douban_link("759762", "508802414"), "douban://douban.com/group/759762/report?topic_id=508802414&type=topic"),
    ]
    ok = ok and all(got == exp for got, exp in samples)
    print("自检通过：5 组 BV/AV 样例 + 4 平台模板" if ok else "自检失败")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description="卷丝专用多平台直达链接生成器")
    ap.add_argument("--platform", choices=["bili", "xhs", "dy", "douban"], help="单条生成：平台")
    ap.add_argument("--id", help="B站 BV/AV 号或链接；小红书 24 位笔记 ID 或链接")
    ap.add_argument("--object-id", help="抖音作品 ID (object_id)")
    ap.add_argument("--owner-id", default="", help="抖音作者 ID (sec_owner_id)")
    ap.add_argument("--report-type", default="images", help="抖音 report_type，默认 images")
    ap.add_argument("--group-id", help="豆瓣小组 ID")
    ap.add_argument("--topic-id", help="豆瓣帖子 ID")
    ap.add_argument("--input", help="批量输入文件（每行一条；'-' 表示标准输入）")
    ap.add_argument("--output", help="批量输出文件；缺省打印到标准输出")
    ap.add_argument("--format", choices=["csv", "txt"], default="csv", help="批量输出格式，默认 csv")
    ap.add_argument("--selftest", action="store_true", help="运行算法与模板自检")
    args = ap.parse_args()

    if args.selftest:
        return 0 if selftest() else 1

    if args.platform:
        try:
            if args.platform == "bili":
                if not args.id:
                    raise ValueError("缺少 --id")
                _, avid = find_bili_id(args.id)
                link = bili_link(avid)
            elif args.platform == "xhs":
                if not args.id:
                    raise ValueError("缺少 --id")
                m = re.search(r"[0-9a-fA-F]{24}", args.id)
                if not m:
                    raise ValueError("需要 24 位十六进制笔记 ID")
                link = xhs_link(m.group(0).lower())
            elif args.platform == "dy":
                if not args.object_id or not re.fullmatch(r"\d{8,25}", args.object_id):
                    raise ValueError("缺少合法的数字 --object-id")
                link = dy_link(args.object_id, args.owner_id, args.report_type)
            else:
                if not args.group_id or not args.topic_id:
                    raise ValueError("缺少 --group-id 或 --topic-id")
                link = douban_link(args.group_id, args.topic_id)
            print(link)
            return 0
        except ValueError as e:
            print("错误：" + str(e), file=sys.stderr)
            return 1

    if not args.input:
        ap.print_help()
        return 1

    stream = sys.stdin if args.input == "-" else open(args.input, encoding="utf-8-sig")
    rows, fails = [], 0
    try:
        for lineno, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                r = parse_line(line)
                rows.append((PLATFORM_NAMES[r["platform"]], r["params"], r["link"]))
            except ValueError as e:
                fails += 1
                print(f"第 {lineno} 行失败（{line.strip()}）：{e}", file=sys.stderr)
    finally:
        if stream is not sys.stdin:
            stream.close()

    out = open(args.output, "w", encoding="utf-8-sig", newline="") if args.output else sys.stdout
    try:
        if args.format == "csv":
            w = csv.writer(out)
            w.writerow(["platform", "params", "link"])
            w.writerows(rows)
        else:
            for _, _, link in rows:
                print(link, file=out)
    finally:
        if out is not sys.stdout:
            out.close()
    print(f"成功 {len(rows)} 条，失败 {fails} 条", file=sys.stderr)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
