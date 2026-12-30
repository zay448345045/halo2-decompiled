#!/usr/bin/env python3
"""Publish the freshly built APK straight to the AtomGit release from the runner.

Reads ATOMGIT_TOKEN, TAG and APK from the environment. Creates the AtomGit
release when missing, uploads the APK through the OBS upload_url and verifies
the uploaded asset size. Exits with a non-zero status on any failure.
"""

import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

TAG = os.environ["TAG"]
APK = os.environ.get("APK", "dist/halo2.apk")
TOKEN = os.environ.get("ATOMGIT_TOKEN", "").strip()
REPO = os.environ.get("ATOMGIT_REPO", "aztcd/halo2-android-debug")
API = "https://atomgit.com/api/v5/repos/" + REPO


def call(method, url, payload=None, headers=None, raw=None, timeout=600):
    data = raw if raw is not None else (
        json.dumps(payload).encode() if payload is not None else None)
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def jcall(method, path, payload=None):
    status, body = call(method, path, payload)
    text = body.decode("utf-8", "replace")
    try:
        data = json.loads(text) if text.strip() else {}
    except ValueError:
        data = {"raw": text[:300]}
    return status, data


def main():
    if not TOKEN:
        print("ATOMGIT_TOKEN is not configured; skipping the AtomGit publish step.")
        return 0
    if not os.path.isfile(APK):
        print("APK not found: " + APK)
        return 1

    size = os.path.getsize(APK)
    with open(APK, "rb") as handle:
        payload = handle.read()
    digest = hashlib.sha256(payload).hexdigest()
    print("APK %s (%d bytes, sha256 %s)" % (APK, size, digest))

    tok = "access_token=" + TOKEN
    asset = os.path.basename(APK)

    status, branch = jcall("GET", "%s/branches/main?%s" % (API, tok))
    if status != 200:
        print("AtomGit branch lookup failed: HTTP %d %s" % (status, branch))
        return 1
    commit = (branch.get("commit") or {}).get("id") or branch.get("sha")
    print("AtomGit main commit: %s" % commit)

    status, rel = jcall("GET", "%s/releases/%s?%s" % (API, TAG, tok))
    if status == 200:
        print("AtomGit release %s already exists; reusing it." % TAG)
    else:
        number = TAG.rsplit("-", 1)[-1]
        status, rel = jcall("POST", "%s/releases?%s" % (API, tok), {
            "tag_name": TAG,
            "name": "Halo 2 (native port) Android %s" % number,
            "body": "Native Android build (64-bit ARM) built and published by GitHub Actions run %s."
                    % number,
            "target_commitish": commit,
            "prerelease": False,
        })
        if status not in (200, 201):
            print("AtomGit release creation failed: HTTP %d %s" % (status, rel))
            return 1
        print("AtomGit release %s created." % TAG)

    status, up = jcall("GET", "%s/releases/%s/upload_url?%s&file_name=%s"
                       % (API, TAG, tok, asset))
    if status != 200 or not up.get("url"):
        print("AtomGit upload_url failed: HTTP %d %s" % (status, up))
        return 1

    status, body = call("PUT", up["url"], headers=up.get("headers") or {}, raw=payload)
    print("OBS PUT: HTTP %d %s" % (status, body[:200].decode("utf-8", "replace")))
    if status not in (200, 201, 204):
        return 1

    status, rel = jcall("GET", "%s/releases/%s?%s" % (API, TAG, tok))
    if status != 200:
        print("AtomGit release verification failed: HTTP %d %s" % (status, rel))
        return 1
    found = False
    for entry in rel.get("assets") or []:
        if entry.get("name") == asset:
            found = True
            print("AtomGit asset: %s %s bytes state=%s"
                  % (entry.get("name"), entry.get("size"), entry.get("state")))
            if int(entry.get("size") or 0) != size:
                print("Asset size mismatch: %s != %s" % (entry.get("size"), size))
                return 1
    if not found:
        print("Asset %s is missing from the AtomGit release." % asset)
        return 1

    print("AtomGit download: https://atomgit.com/%s/releases/download/%s/%s"
          % (REPO, TAG, asset))
    return 0


if __name__ == "__main__":
    sys.exit(main())