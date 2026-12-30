"""Deleting a project (主页 › 项目 › 删除项目, 2026-12-30): its episodes and voice library go, exported videos stay, nothing goes
while an episode is at work; without `episodes` a project is only split up. Run: python tests/test_series.py"""
import home  # noqa: F401  (a throw-away home, before dubduo)
from fastapi.testclient import TestClient

from dubduo import layout, pipeline, server
from dubduo.paths import EXPORTS_NAME
from dubduo.project import Project, list_projects

fails = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        fails.append(what)


c = TestClient(server.app)


def project(name, n):
    s = c.post("/api/series", json={"name": name}).json()
    ids = []
    for i in range(n):
        p = Project(id=f"{name}_{i}", name=f"{name} {i}", source="", series_id=s["id"])
        p.save()
        ids.append(p.id)
    server._sync()
    return s["id"], ids


sid, ids = project("Alpha", 2)
other, others = project("Beta", 1)
folder = layout.series_file(sid).parent
out = folder / EXPORTS_NAME / "done.mkv"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_bytes(b"video")
check(c.get(f"/api/projects/{ids[0]}/cover").status_code == 404, "an episode without a video has no cover, and says so")

real, pipeline.active_for = pipeline.active_for, lambda pid: pid == ids[1]
r = c.delete(f"/api/series/{sid}?episodes=1")
check(r.status_code == 409 and len(list_projects()) == 3, "nothing is deleted while one of its episodes is at work")
pipeline.active_for = real

r = c.delete(f"/api/series/{sid}?episodes=1")
left = [x["id"] for x in list_projects()]
check(r.status_code == 200 and left == others, f"the project goes with its episodes, the others stay: {left}")
check(out.read_bytes() == b"video", "an exported video stays")
check([s["id"] for s in c.get("/api/series").json()] == [other], "the project is no longer listed")

c.delete(f"/api/series/{other}")
check([x["id"] for x in list_projects()] == others, "splitting a project up deletes no episode")

print(f"{len(fails)} failed" if fails else "all passed")
raise SystemExit(bool(fails))
