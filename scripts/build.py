#!/usr/bin/env python3
"""Build and validate the official XCPC-Beginner-Guide knowledge_pack plugin."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

PLUGIN_ID = "xcpc-beginner-guide"
PLUGIN_NAME = "XCPC 萌新入门指南"
PLUGIN_DESC = "【打破信息差】萌新认识与入门算法竞赛离线手册（按章拆分导航，原作者 Resot，非商业性转载）"
UPSTREAM_REPO = "https://github.com/NullResot/XCPC-Beginner-Guide"
HOMEPAGE = "https://github.com/lihaoze123/xcpc-plugin-xcpc-beginner-guide"

PACK_SOFT_LIMIT_BYTES = 60 * 1024 * 1024
SKIP_NAMES = {".DS_Store", "Thumbs.db", ".git", "node_modules"}
RASTER_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".apng", ".webp", ".bmp"}

KNOWN_SLUGS = {
    "阅前须知": "preface",
    "文章大纲": "outline",
    "学术诚信": "academic-integrity",
    "常见术语": "terminology",
    "阶段任务": "milestones",
    "关于训练": "training",
    "竞赛概念": "contest-concepts",
    "比赛介绍": "contests",
    "关键网站": "key-websites",
    "代码工具": "code-tools",
    "结语与致谢": "acknowledgements",
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def default_calver() -> str:
    now = dt.datetime.now(dt.timezone.utc)
    return f"{now.year}.{now.month}.{now.day}"


def ensure_upstream(upstream_arg: str | None, work_dir: Path) -> Path:
    if upstream_arg:
        p = Path(upstream_arg).resolve()
        if not (p / "README.md").is_file():
            raise SystemExit(f"Upstream directory missing README.md: {p}")
        return p
    target = work_dir / "upstream"
    if target.exists():
        shutil.rmtree(target)
    subprocess.run(
        ["git", "clone", "--depth", "1", UPSTREAM_REPO + ".git", str(target)],
        check=True,
    )
    return target


def promote_headings(text: str) -> str:
    """Promote ### -> ##, #### -> ### outside fenced code blocks."""
    out: list[str] = []
    in_fence = False
    fence_char = ""
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            ch = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_char = ch
            elif stripped.startswith(fence_char):
                in_fence = False
                fence_char = ""
            out.append(line)
            continue
        if not in_fence and re.match(r"^#{3,6}\s+", line):
            out.append(line[1:])
        else:
            out.append(line)
    return "\n".join(out)


def split_readme_into_chapters(readme_text: str, docs_dir: Path) -> list[tuple[str, str]]:
    """Split single README.md on H2 (`## `) into structured chapter files + nav entries."""
    lines = readme_text.splitlines()
    intro_lines: list[str] = []
    sections: list[tuple[str, list[str]]] = []
    cur_title: str | None = None
    cur_body: list[str] = []

    in_fence = False
    fence_char = ""
    for line in lines:
        stripped = line.lstrip()
        if stripped.startswith("```") or stripped.startswith("~~~"):
            ch = stripped[:3]
            if not in_fence:
                in_fence = True
                fence_char = ch
            elif stripped.startswith(fence_char):
                in_fence = False
                fence_char = ""
            if cur_title is None:
                intro_lines.append(line)
            else:
                cur_body.append(line)
            continue

        if not in_fence and line.startswith("## "):
            if cur_title is not None:
                sections.append((cur_title, cur_body))
            cur_title = line[3:].strip()
            cur_body = []
        else:
            if cur_title is None:
                intro_lines.append(line)
            else:
                cur_body.append(line)

    if cur_title is not None:
        sections.append((cur_title, cur_body))

    # Merge intro + "阅前须知" + "文章大纲" into index.md, drop pure "[TOC]" section
    index_parts = ["\n".join(intro_lines).strip()]
    chapters: list[tuple[str, str]] = []
    chapter_idx = 0

    for title, body_lines in sections:
        body = "\n".join(body_lines).strip()
        if title == "阅读索引" and (body == "[TOC]" or not body):
            continue
        if title in ("阅前须知", "文章大纲"):
            index_parts.append(f"## {title}\n\n{body}")
            continue

        chapter_idx += 1
        slug = KNOWN_SLUGS.get(title) or f"chapter-{chapter_idx:02d}"
        filename = f"{chapter_idx:02d}-{slug}.md"
        promoted = promote_headings(body)
        content = f"# {title}\n\n{promoted}\n"
        (docs_dir / filename).write_text(content, encoding="utf-8")
        chapters.append((title, filename))

    (docs_dir / "index.md").write_text("\n\n".join(p for p in index_parts if p) + "\n", encoding="utf-8")
    return [("概览与阅前须知", "index.md")] + chapters


def copy_clean_assets(src_assets: Path, dst_assets: Path) -> int:
    total = 0
    if not src_assets.is_dir():
        return 0
    for dirpath, dirnames, filenames in os.walk(src_assets, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_NAMES and not (Path(dirpath) / d).is_symlink()
        )
        rel = Path(dirpath).relative_to(src_assets)
        out_dir = dst_assets / rel
        out_dir.mkdir(parents=True, exist_ok=True)
        for fn in sorted(filenames):
            if fn in SKIP_NAMES:
                continue
            src = Path(dirpath) / fn
            if src.is_symlink() or not src.is_file():
                continue
            dst = out_dir / fn
            shutil.copy2(src, dst)
            total += dst.stat().st_size
    return total


def spill_media_if_needed(
    pack_dir: Path,
    version: str,
    out_dir: Path,
) -> tuple[str | None, str | None, int]:
    all_files: list[tuple[int, Path]] = []
    total = 0
    for p in pack_dir.rglob("*"):
        if p.is_file():
            sz = p.stat().st_size
            total += sz
            all_files.append((sz, p))

    if total <= PACK_SOFT_LIMIT_BYTES:
        return None, None, total

    rasters = [(sz, p) for sz, p in all_files if p.suffix.lower() in RASTER_EXTENSIONS]
    rasters.sort(key=lambda x: x[0], reverse=True)
    spilled: list[Path] = []
    for sz, p in rasters:
        if total <= PACK_SOFT_LIMIT_BYTES:
            break
        spilled.append(p)
        total -= sz

    media_name = f"{PLUGIN_ID}-media.kpack.tar.zst"
    media_path = out_dir / media_name
    media_files: dict[str, str] = {}
    stage_media = out_dir / "_media_stage"
    if stage_media.exists():
        shutil.rmtree(stage_media)
    stage_media.mkdir(parents=True)

    for p in sorted(spilled):
        rel = p.relative_to(pack_dir).as_posix()
        media_files[rel] = sha256_file(p)
        dst = stage_media / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(dst))

    lines = [f'pack_id = "{PLUGIN_ID}"', f'version = "{version}"', "", "[files]"]
    for rel, digest in sorted(media_files.items()):
        lines.append(f'"{rel}" = "{digest}"')
    (stage_media / "media.toml").write_text("\n".join(lines) + "\n", encoding="utf-8")

    tar_path = out_dir / f"{PLUGIN_ID}-media.kpack.tar"
    with tarfile.open(tar_path, "w") as tf:
        for p in sorted(stage_media.rglob("*")):
            if p.is_file():
                tf.add(p, arcname=p.relative_to(stage_media).as_posix())
    subprocess.run(["zstd", "-q", "-f", "-19", str(tar_path), "-o", str(media_path)], check=True)
    tar_path.unlink(missing_ok=True)
    shutil.rmtree(stage_media)
    return media_name, sha256_file(media_path), total


def main() -> None:
    parser = argparse.ArgumentParser(description="Build XCPC-Beginner-Guide knowledge_pack plugin")
    parser.add_argument("--upstream", help="Path to existing XCPC-Beginner-Guide checkout")
    parser.add_argument("--version", default=default_calver(), help="SemVer/CalVer version (default: YYYY.M.D)")
    parser.add_argument("--out", default="dist", help="Output directory")
    parser.add_argument("--xcpc-bin", default=os.environ.get("XCPC_BIN", "xcpc"), help="Path to xcpc CLI binary")
    parser.add_argument("--skip-xcpc", action="store_true", help="Skip xcpc plugin check/pack")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    out_dir = (repo_root / args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    upstream = ensure_upstream(args.upstream, out_dir)
    stage_dir = out_dir / "stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    pack_dir = stage_dir / "pack"
    docs_dst = pack_dir / "docs"
    docs_dst.mkdir(parents=True)

    readme_text = (upstream / "README.md").read_text(encoding="utf-8")
    nav_entries = split_readme_into_chapters(readme_text, docs_dst)
    print(f"[build] split README.md into {len(nav_entries)} chapters")

    assets_bytes = copy_clean_assets(upstream / "assets", docs_dst / "assets")
    print(f"[build] copied {assets_bytes / 1024 / 1024:.2f} MiB of assets")

    mkdocs_lines = [
        f'site_name: "{PLUGIN_NAME}"',
        "docs_dir: docs",
        "nav:",
    ]
    for title, rel_file in nav_entries:
        escaped = title.replace('"', '\\"')
        mkdocs_lines.append(f'  - "{escaped}": {rel_file}')
    (pack_dir / "mkdocs.yml").write_text("\n".join(mkdocs_lines) + "\n", encoding="utf-8")

    shutil.copy2(repo_root / "LICENSE", pack_dir / "LICENSE")
    shutil.copy2(repo_root / "LICENSE", stage_dir / "LICENSE")

    media_name, media_sha, final_bytes = spill_media_if_needed(pack_dir, args.version, out_dir)
    print(f"[build] final pack/ size: {final_bytes / 1024 / 1024:.2f} MiB (companion media: {media_name or 'none'})")

    pack_toml_lines = [
        f'pack_id = "{PLUGIN_ID}"',
        f'name = "{PLUGIN_NAME}"',
        f'version = "{args.version}"',
        f'description = "{PLUGIN_DESC}"',
        f'upstream_repo = "{UPSTREAM_REPO}"',
        'license = "NonCommercial-Repost"',
        'layout_flavor = "mkdocs"',
        'docs_dir = "docs"',
    ]
    if media_name and media_sha:
        pack_toml_lines.append(f'companion_media_pack = "{media_name}"')
        pack_toml_lines.append(f'companion_media_sha256 = "{media_sha}"')
    pack_toml_lines.extend([
        "",
        "[attribution]",
        'title = "【打破信息差】萌新认识与入门算法竞赛"',
        'author = "Resot"',
        f'source = "{UPSTREAM_REPO}"',
        f'license_url = "{UPSTREAM_REPO}#%E9%98%85%E5%89%8D%E9%A1%BB%E7%9F%A5"',
        "",
    ])
    (pack_dir / "pack.toml").write_text("\n".join(pack_toml_lines), encoding="utf-8")

    manifest_toml = f'''id = "{PLUGIN_ID}"
name = "{PLUGIN_NAME}"
version = "{args.version}"
description = "{PLUGIN_DESC}"
author = "XCPC Workstation"
homepage = "{HOMEPAGE}"
capabilities = ["knowledge_pack"]

[[knowledge_packs]]
id = "{PLUGIN_ID}"
name = "{PLUGIN_NAME}"
path = "pack"
license = "NonCommercial-Repost"
upstream_repo = "{UPSTREAM_REPO}"
'''
    (stage_dir / "manifest.toml").write_text(manifest_toml, encoding="utf-8")

    if args.skip_xcpc:
        return

    print(f"[check] {args.xcpc_bin} plugin check {stage_dir}")
    check_out = subprocess.check_output(
        [args.xcpc_bin, "plugin", "check", str(stage_dir), "--json"],
        text=True,
    )
    check_data = json.loads(check_out)
    if not check_data.get("ok"):
        raise SystemExit(f"xcpc plugin check failed:\n{check_out}")

    zip_path = out_dir / f"{PLUGIN_ID}-{args.version}.zip"
    print(f"[pack]  {zip_path}")
    pack_out = subprocess.check_output(
        [args.xcpc_bin, "plugin", "pack", str(stage_dir), "-o", str(zip_path), "--json"],
        text=True,
    )
    pack_data = json.loads(pack_out)
    zip_sha = sha256_file(zip_path)
    zip_mb = zip_path.stat().st_size / 1024 / 1024
    print(f"[done]  {zip_path.name} ({zip_mb:.2f} MiB) sha256={zip_sha}")
    print(json.dumps({
        "id": PLUGIN_ID,
        "version": args.version,
        "zip": str(zip_path),
        "sha256": zip_sha,
        "chapters": [t for t, _ in nav_entries],
        "size_bytes": pack_data.get("size_bytes"),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
