"""Host launcher. Python standard library only."""

import json, os, secrets, subprocess, sys
from pathlib import Path

os.chdir(Path(__file__).resolve().parent)
cmd = sys.argv[1] if len(sys.argv) > 1 else "start"
if cmd not in ("test", "start", "demo", "stop", "env"):
    sys.exit("python run.py [start|test|demo|stop|env]")
if not Path(".env").exists():
    with os.fdopen(os.open(".env", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        for key in ("DB_PASSWORD", "TOKEN_ALICE", "TOKEN_BOB"):
            print(key + "=" + secrets.token_hex(24), file=f)
if cmd == "env":
    sys.exit()
env = os.environ.copy()
test = cmd == "test"
env.update(MODE="mock" if test else "real", PORT="18000" if test else "8000")


def compose(*args, **kwargs):
    subprocess.run(
        ["docker", "compose", "-p", "nimbuscheck" if test else "nimbus", *args],
        env=env,
        check=True,
        **kwargs,
    )


if cmd == "stop":
    compose("down")
elif test:
    try:
        compose("up", "-d", "--build", "--wait")
        compose(
            "exec",
            "-T",
            "agent",
            "python",
            "-m",
            "pytest",
            "-q",
            "-s",
            "-p",
            "no:cacheprovider",
        )
    finally:
        compose("down")
elif cmd == "demo":
    with open("demo.json.tmp", "wb") as out:
        compose("exec", "-T", "agent", "python", "client.py", "demo", stdout=out)
    json.loads(Path("demo.json.tmp").read_bytes())
    Path("demo.json.tmp").replace("demo.json")
    print("demo.json")
else:
    config = json.loads(Path("config.json").read_text(encoding="utf-8"))
    for key in ("model", "embed"):
        if subprocess.run(
            ["ollama", "show", config[key]], stdout=subprocess.DEVNULL
        ).returncode:
            subprocess.run(["ollama", "pull", config[key]], check=True)
    compose("up", "-d", "--build", "--wait")
    compose(
        "exec",
        "-T",
        "agent",
        "python",
        "client.py",
        "chat",
        "demo",
        "Какой у меня тариф и лимит загрузки файла?",
    )
