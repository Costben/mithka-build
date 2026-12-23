#!/usr/bin/env python3
"""Turn a fresh checkout of iebb/mithka into this build's source tree.

Everything this builder changes is applied here, against the upstream sources,
so the checkout itself stays pristine and the diff is one readable script
instead of a vendored copy. Every substitution asserts on its anchor: when
upstream moves the code this patches, the build fails loudly here instead of
shipping a half-patched app.

Usage:
    apply.py --src DIR --application-id ID --app-name NAME
             --update-owner OWNER --update-repo REPO --version-code N
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent


class PatchError(RuntimeError):
    pass


def read(path: pathlib.Path) -> str:
    if not path.is_file():
        raise PatchError(f"missing file: {path}")
    return path.read_text(encoding="utf-8")


def write(path: pathlib.Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def replace_once(text: str, old: str, new: str, what: str) -> str:
    if text.count(old) != 1:
        raise PatchError(f"anchor not found exactly once: {what}")
    return text.replace(old, new, 1)


def replace_regex(text: str, pattern: str, new: str, what: str) -> str:
    updated, count = re.subn(pattern, new, text, count=1, flags=re.DOTALL)
    if count != 1:
        raise PatchError(f"anchor not found: {what}")
    return updated


def patch_application_id(src: pathlib.Path, application_id: str) -> None:
    """Keep the Kotlin namespace, change only the installed package name.

    The namespace decides where `R` and the Kotlin sources live, so it stays
    `ad.neko.mithka`; only `applicationId` — what the system and any Firebase
    config see — changes.
    """
    path = src / "android/app/build.gradle.kts"
    text = read(path)
    text = replace_once(
        text,
        'applicationId = "ad.neko.mithka"',
        f'applicationId = "{application_id}"',
        "android applicationId",
    )
    write(path, text)


def patch_manifest_label(src: pathlib.Path, app_name: str) -> None:
    if app_name == "Mithka":
        return
    path = src / "android/app/src/main/AndroidManifest.xml"
    text = read(path)
    if 'android:label="Mithka"' not in text:
        raise PatchError("anchor not found: manifest label")
    write(path, text.replace('android:label="Mithka"', f'android:label="{app_name}"'))


def patch_release_feed(src: pathlib.Path, owner: str, repo: str) -> None:
    path = src / "lib/update/release_feed.dart"
    text = read(path)
    legacy_repo = "const _owner = 'iebb';\nconst _repo = 'mithka';"
    env_repo = (
        "const updateRepository = String.fromEnvironment(\n"
        "  'MITHKA_UPDATE_REPOSITORY',\n"
        "  defaultValue: 'iebb/mithka',\n"
        ");"
    )
    if legacy_repo in text:
        text = replace_once(
            text,
            legacy_repo,
            f"const _owner = '{owner}';\nconst _repo = '{repo}';",
            "release feed owner/repo",
        )
    elif env_repo in text:
        text = replace_once(
            text,
            env_repo,
            "const updateRepository = String.fromEnvironment(\n"
            "  'MITHKA_UPDATE_REPOSITORY',\n"
            f"  defaultValue: '{owner}/{repo}',\n"
            ");",
            "release feed default repository",
        )
    else:
        raise PatchError("anchor not found: release feed owner/repo")
    # This builder publishes `<upstream version>.<build sequence>`, so a rebuilt
    # or re-patched package is still newer than the install it replaces; the
    # comparison therefore has to look at the fourth component too.
    text = replace_regex(
        text,
        r"/// >0 if a>b, <0 if a<b, 0 if equal — compares the X\.Y\.Z triple\.\n"
        r"int compareReleaseVersions\(String a, String b\) \{.*?"
        r"return numbers\.sublist\(0, 3\);\n\}",
        """/// >0 if a>b, <0 if a<b, 0 if equal — compares up to four components.
int compareReleaseVersions(String a, String b) {
  final pa = _components(a);
  final pb = _components(b);
  for (var i = 0; i < pa.length; i++) {
    if (pa[i] != pb[i]) return pa[i] - pb[i];
  }
  return 0;
}

List<int> _components(String version) {
  // Strip any "+build" / pre-release suffix, then parse up to 4 numbers.
  final core = version.split(RegExp(r'[+\\-]')).first;
  final numbers = core
      .split('.')
      .map((part) => int.tryParse(part.trim()) ?? 0)
      .toList();
  while (numbers.length < 4) {
    numbers.add(0);
  }
  return numbers.sublist(0, 4);
}""",
        "release version comparison",
    )
    write(path, text)


def patch_about_links(src: pathlib.Path, owner: str, repo: str) -> None:
    """Point the About page's GitHub row at the repository that ships updates.

    Cosmetic only, so a shape change upstream is a no-op rather than a build
    failure.
    """
    path = src / "lib/settings/about_view.dart"
    if not path.is_file():
        return
    text = read(path)
    updated = text.replace(
        "_githubUrl = 'https://github.com/iebb/mithka'",
        f"_githubUrl = 'https://github.com/{owner}/{repo}'",
    ).replace(
        "value: 'github.com/iebb/mithka'",
        f"value: 'github.com/{owner}/{repo}'",
    )
    if updated != text:
        write(path, updated)


def write_version_code(src: pathlib.Path, version_code: int) -> None:
    if not 1 <= version_code <= 2_100_000_000:
        raise PatchError(f"versionCode out of range: {version_code}")
    (src / "android/version-code.txt").write_text(f"{version_code}\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", required=True, type=pathlib.Path)
    parser.add_argument("--application-id", required=True)
    parser.add_argument("--app-name", default="Mithka")
    parser.add_argument("--update-owner", required=True)
    parser.add_argument("--update-repo", required=True)
    parser.add_argument("--version-code", required=True, type=int)
    args = parser.parse_args()

    src: pathlib.Path = args.src.resolve()
    try:
        patch_application_id(src, args.application_id)
        patch_manifest_label(src, args.app_name)
        patch_release_feed(src, args.update_owner, args.update_repo)
        patch_about_links(src, args.update_owner, args.update_repo)
        write_version_code(src, args.version_code)
    except PatchError as error:
        print(f"patch failed: {error}", file=sys.stderr)
        print(
            "upstream moved the code this builder patches; update patches/apply.py",
            file=sys.stderr,
        )
        return 1

    print(f"patched {src} -> {args.application_id} (versionCode {args.version_code})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
