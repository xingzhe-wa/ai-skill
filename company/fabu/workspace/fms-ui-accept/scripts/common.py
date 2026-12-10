#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fms-ui-accept 共用的事实与路径（规则 1「事实先齐」的落点：项目事实只写在这里，各脚本不各自猜）。

只放事实，不放凭据：Solace 账号是 fms-server simulate-* 脚本自带的默认值，不在这里重复。
每条事实后面写了出处，改之前先核对出处还成立。
"""
import os
import re
import subprocess

HERE = os.path.dirname(os.path.realpath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def _find_console_repo():
    """定位控制台仓根（有 issues/fms 与 core/ 的那层）。

    12-09 技能从 <控制台仓>/.claude/skills 迁到 <工作区>/.agents/skills：老的
    「上三级」推算会落到工作区根，issues/ 就找不到了。改成优先环境变量，
    其次从技能目录逐级上溯探测，最后才回退老布局。
    """
    def is_console(p):
        return os.path.isdir(os.path.join(p, "issues", "fms")) and os.path.isfile(
            os.path.join(p, "core", "config.py")
        )

    env = os.environ.get("FMS_UI_ACCEPT_CONSOLE_REPO")
    if env:
        return os.path.realpath(env)
    # 老布局：<控制台仓>/.claude/skills/fms-ui-accept/scripts，上三级即仓根
    d = HERE
    for _ in range(8):
        d = os.path.dirname(d)
        if is_console(d):
            return d
    # 新布局 .agents/skills 不在控制台仓祖先链上，只能按已知位置找
    home = os.path.expanduser("~")
    for cand in (
        os.path.join(home, "fabu", "code", "fms", "ones-issue-analysis"),
        os.path.join(home, "workspace", "fms", "ones-issue-analysis"),
    ):
        if is_console(cand):
            return os.path.realpath(cand)
    return os.path.realpath(os.path.join(SKILL_DIR, "..", "..", ".."))


# 软链安装也按真实路径算
CONSOLE_REPO = _find_console_repo()
# 工作区 = 控制台仓往上两级：本机 /Users/wa/fabu/code，开发机 ~/users/<人>/workspace（core/delivered.py 同一个算法）
WORKSPACE = os.path.realpath(os.path.join(CONSOLE_REPO, "..", ".."))

# 四台开发机（ssh 别名）与控制台仓在机器上的路径（12-02 四台实测一致）
DEV_HOSTS = ["dev13", "dev14", "dev15", "dev16"]
REMOTE_REPO = os.environ.get(
    "FMS_UI_ACCEPT_REMOTE_REPO", "/home/portman/users/wuan/workspace/fms/ones-issue-analysis")

# 测试环境云控：publish-test 把 fms-display 推到 test、fms-server 推到 master，CI 自动发布到这里
# （fabu-deploy fms-k8s/global-fms.yaml 的 fms-front.host；12-02 实测 http 200，https 不通）
TEST_CONSOLE_URL = os.environ.get("FMS_UI_ACCEPT_CONSOLE_URL", "http://test.psa-fms.fabu.ai")
# fms-server simulate-* 的 --env 取值；test = tcp://192.168.3.192:55555，与 global-fms.yaml 的 solace.host 一致
TEST_SOLACE_ENV = "test"

# 工作区里的源码仓 / 部署仓（profiles/psa/profile.json 的 rel；fabu-deploy 是 GitOps 仓）
REPOS = {
    "fms-server": os.path.join(WORKSPACE, "psa-ahtfms", "fms-server"),
    "fms-display": os.path.join(WORKSPACE, "psa-ahtfms", "fms-display"),
    "fabu-deploy": os.path.join(WORKSPACE, "fabu-deploy"),
}
# 各仓的测试发布分支（profiles/psa/branch-rules.json 的 deploy，只列 UI 验收会核的仓）
TEST_BRANCH = {"fms-server": "master", "fms-display": "test"}
# 测试渠道构建的镜像 tag 长什么样：fms-server master 是裸的 <sha8>，fms-display test 是 test-<sha8>；
# tag 前缀不是这个的服务，就是被别的分支的构建覆盖着（global-fms.yaml 里 fms-routing 常这样）
TEST_TAG_SLUG = {"fms-server": "", "fms-display": "test"}
# GitOps 里各服务由哪个仓构建（global-fms.yaml 的 image 行；fms-scheduling / fms-hdmap 是别的仓，不在这里）
SERVICE_REPO = {
    "fms-front": "fms-display",
    "fms-system": "fms-server",
    "fms-jobflow": "fms-server",
    "fms-gateway": "fms-server",
    "fms-routing": "fms-server",
}
GITOPS_FILE = "fms-k8s/global-fms.yaml"
IMAGE_RE = re.compile(r"image:\s*\S*/psa/(?P<svc>[a-z0-9-]+):(?P<tag>[A-Za-z0-9_.-]+)")
TAG_SHA_RE = re.compile(r"^(?:(?P<slug>[a-z0-9][a-z0-9-]*)-)?(?P<sha>[0-9a-f]{8})$")

# fms-server 现成的模拟工具（.claude/skills/<skill>/scripts/<脚本>，六个都带 --dry-run / --env）
TOOLS = {
    "htms": ("simulate-htms-message", "simulate_htms_message.py"),
    "ns": ("simulate-ns-message", "simulate_ns_message.py"),
    "alarm": ("simulate-vehicle-alarm", "simulate_vehicle_alarm.py"),
    "job-scenario": ("simulate-job-scenario", "simulate_job_scenario.py"),
    "cockpit": ("simulate-cockpit-register", "simulate_cockpit_register.py"),
    "endfeed": ("simulate-endfeed-clearance", "simulate_endfeed_clearance.py"),
}


def repo(name):
    p = REPOS[name]
    if not os.path.isdir(p):
        raise SystemExit("找不到 %s：%s（工作区按 %s 算；克隆到工作区的对应目录，或改 common.py 的 REPOS）" % (name, p, WORKSPACE))
    return p


def git(root, *args, timeout=120):
    """git -C <root> ... → (rc, stdout, stderr)，都 strip。"""
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def tag_sha(tag):
    """镜像 tag → (分支 slug, 提交前 8 位)：fms-front 是 <分支 slug>-<sha8>（fms-display ci/bump-image-tag.sh），服务镜像直接是 <sha8>。"""
    m = TAG_SHA_RE.match(tag)
    return (m.group("slug") or "", m.group("sha")) if m else (None, None)
