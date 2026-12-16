"""Guards against deployment mistakes that tests of the Python code cannot see."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_the_backend_port_is_not_published_to_the_internet():
    compose = (ROOT / 'docker-compose.yml').read_text()
    published = re.findall(r'^\s*-\s*"?(\d{1,3}(?:\.\d{1,3}){3})?:?(\d+):(\d+)"?\s*$', compose, re.M)
    mappings = re.findall(r'^\s*-\s*"([^"]*\d+:\d+)"\s*$', compose, re.M)
    backend = [m for m in mappings if m.endswith(':8000')]
    assert backend and all(m.startswith('127.0.0.1:') for m in backend), backend
    # nothing besides nginx (80/443) may be reachable from outside; databases and Redis must not be published at all
    assert not any(m.endswith((':5432', ':6379')) for m in mappings)


def test_the_container_does_not_run_as_root():
    dockerfile = (ROOT / 'Dockerfile').read_text()
    assert re.search(r'^USER\s+(?!root\b)\S+', dockerfile, re.M)
    assert dockerfile.index('collectstatic') < dockerfile.index('USER ')       # build steps that need root come first


def test_the_deploy_guide_does_not_tell_you_to_create_demo_admins():
    guide = (ROOT / 'DEPLOYMENT.md').read_text()
    commands = [l for l in guide.splitlines() if 'seed_demo_users' in l and not l.lstrip().startswith('#')]
    assert not commands


def test_the_example_environment_files_do_not_ship_a_usable_secret_key():
    for name in ('.env.example', '.env.production.example'):
        text = (ROOT / name).read_text()
        key = re.search(r'^SECRET_KEY=(.*)$', text, re.M).group(1)
        from config.security import secret_key_problem
        assert secret_key_problem(key), f'{name} contains a SECRET_KEY that would be accepted in production'
