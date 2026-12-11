"""生成 releases.json：商城里每个应用当前最新的 tvOS 安装包（版本、下载地址、大小）。

在 tvhub-store 仓库里由 GitHub 定时任务每小时跑一次（用仓库自带的 GITHUB_TOKEN，每小时 1000 次额度），
App 打开商城只读这一个文件，不再逐个去问 GitHub（匿名每小时只有 60 次，40 多个应用一下就用完）。
挑版本的规则和 App 里 StoreService.pickRelease 保持一致：跳过草稿；应用没标 prerelease 就跳过测试版；
文件名要匹配 asset；下载地址必须是该仓库自己的 Releases 地址。
只用标准库，不装依赖。查询失败的应用沿用上一次的结果，不让一次网络抖动把版本清空。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

here = os.path.dirname(os.path.abspath(__file__))
root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(here)
token = os.environ.get('GITHUB_TOKEN', '')


def get(url):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'tvhub-store'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429) or e.code >= 500:
                time.sleep(5 * (i + 1))
                continue
            raise
        except Exception:
            time.sleep(3 * (i + 1))
    raise RuntimeError('GitHub 查询失败：' + url)


def version(tag):
    v = re.sub(r'^[^0-9]+', '', tag)
    return v or tag


def pick(app, rels):
    pat = re.compile(app['asset'])
    prefix = 'https://github.com/%s/releases/download/' % app['repo']
    for rel in rels:
        if rel.get('draft'):
            continue
        pre = bool(rel.get('prerelease'))
        if pre and not app.get('prerelease'):
            continue
        for a in rel.get('assets') or []:
            name = a.get('name') or ''
            url = a.get('browser_download_url') or ''
            if pat.search(name) and url.startswith(prefix):
                return {
                    'version': version(rel.get('tag_name') or ''),
                    'url': url,
                    'fileName': name,
                    'size': a.get('size') or 0,
                    'published': a.get('updated_at') or rel.get('published_at'),
                    'prerelease': pre,
                    # GitHub 给每个文件记的 SHA-256（2025 年以前上传的没有）。App 有它才会走加速线路，下载完校验。
                    'sha256': (a.get('digest') or '').removeprefix('sha256:') or None,
                }
    return None


def main():
    cat = json.load(open(os.path.join(root, 'catalog.json'), encoding='utf-8'))
    out_path = os.path.join(root, 'releases.json')
    try:
        old = json.load(open(out_path, encoding='utf-8')).get('apps', {})
    except Exception:
        old = {}
    apps, failed = {}, []
    for app in cat['apps']:
        aid = app['id']
        if app.get('repo') and app.get('asset'):
            try:
                r = pick(app, get('https://api.github.com/repos/%s/releases?per_page=10' % app['repo']))
                # 多平台仓库（安卓/iOS/Windows/tvOS 各自发版）最近 10 个里可能没有 tvOS 包，往前多翻几页。
                page = 1
                while r is None and page <= 3:
                    rels = get('https://api.github.com/repos/%s/releases?per_page=100&page=%d' % (app['repo'], page))
                    r = pick(app, rels)
                    if len(rels) < 100:
                        break
                    page += 1
            except Exception as e:
                failed.append(aid)
                print('失败', aid, e)
                r = old.get(aid)
            if r:
                apps[aid] = r
        elif (app.get('download') or '').startswith('https://'):
            apps[aid] = {'version': app.get('version') or '—', 'url': app['download'],
                         'fileName': app['download'].rstrip('/').split('/')[-1], 'size': 0,
                         'published': None, 'prerelease': False}
    if old == apps:
        print('没有变化')
        return
    json.dump({'generated': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'apps': apps},
              open(out_path, 'w', encoding='utf-8', newline='\n'), ensure_ascii=False, indent=1, sort_keys=True)
    print('已更新', len(apps), '个；失败', failed)


main()
