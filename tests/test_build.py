# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 The Linux Foundation

"""Test how build mode hands ``local_build`` to Packer.

The action sets ``local_build=true`` on every build; the
releng-common-packer templates use it to choose SSH options that work
through a bastion. Packer rejects a ``-var`` that names a variable the
template does not declare, so a template without ``local_build`` could
not build at all.

The fixtures run a real ``packer build`` through the action's own step.
That step selects the build ``openstack.<template file name>``, which a
null source cannot match by its type. A build block named ``openstack``
in a file named ``null.builder.pkr.hcl`` gives the null build that exact
name, so the tests need neither a cloud nor a plugin.
"""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).parent.parent
BUILD_STEP = "Execute Packer operation"
TEMPLATE = "null.builder.pkr.hcl"
VARS_FILE = "vars.pkrvars.hcl"

NULL_BUILD = """
source "null" "builder" {
  communicator = "none"
}

build {
  name    = "openstack"
  sources = ["source.null.builder"]
}
"""

# The default fails validation, so the build passes only when something
# sets the variable to true.
LOCAL_BUILD_VARIABLE = """
variable "local_build" {
  type    = bool
  default = false

  validation {
    condition     = var.local_build
    error_message = "The local_build variable is not true."
  }
}
"""

# The step starts an agent and never stops it, which suits a runner that
# is thrown away but would leave one behind for each test run here.
SSH_AGENT_STUB = """#!/bin/sh
echo 'SSH_AUTH_SOCK=/dev/null; SSH_AGENT_PID=0;'
"""


def _build_step_script() -> str:
    """Return the build step's script, read from the action metadata."""
    action = yaml.safe_load((REPO_ROOT / "action.yaml").read_text(encoding="utf-8"))
    for step in action["runs"]["steps"]:
        if step.get("name") == BUILD_STEP:
            return step["run"]
    raise AssertionError(f"step not found in action.yaml: {BUILD_STEP}")


def _run_build(workdir: Path, template: str) -> subprocess.CompletedProcess[str]:
    """Run the build step against a template, as build mode without a bastion."""
    (workdir / TEMPLATE).write_text(template)
    (workdir / VARS_FILE).write_text("")
    (workdir / "cloud-env.json").write_text("{}")

    bin_dir = workdir / "bin"
    bin_dir.mkdir()
    agent = bin_dir / "ssh-agent"
    agent.write_text(SSH_AGENT_STUB)
    agent.chmod(0o755)

    return subprocess.run(
        ["bash", "-c", _build_step_script()],
        cwd=workdir,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "PACKER_PLUGIN_PATH": str(workdir / "plugins"),
            "GITHUB_OUTPUT": str(workdir / "github-output"),
            "MODE": "build",
            "PACKER_TEMPLATE": TEMPLATE,
            "PACKER_VARS_FILE": VARS_FILE,
            "BASTION_IP": "",
        },
    )


@pytest.mark.xfail(strict=True, reason="build mode passes local_build as a -var")
def test_build_accepts_template_without_local_build(tmp_path: Path) -> None:
    """A template that does not declare local_build still builds."""
    result = _run_build(tmp_path, NULL_BUILD)

    assert result.returncode == 0, result.stdout + result.stderr


def test_build_sets_local_build_when_declared(tmp_path: Path) -> None:
    """A template that declares local_build receives it as true."""
    result = _run_build(tmp_path, LOCAL_BUILD_VARIABLE + NULL_BUILD)

    assert result.returncode == 0, result.stdout + result.stderr
