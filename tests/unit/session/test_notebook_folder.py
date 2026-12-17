"""A notebook kept in a tenant's notebooks folder belongs to that tenant: `toft.init()` takes
the tenant from there, and asking for another is TENANT_MISMATCH. The kernel names its
notebook (JupyterLab's `JPY_SESSION_NAME`, VS Code's `__vsc_ipynb_file__`). And a session
with no environment named takes `TOFT_ENVIRONMENT`."""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import toft
from toft.core.errors import HandlerError


def refused(call, code: str) -> HandlerError:
    with pytest.raises(HandlerError) as e:
        call()
    assert e.value.code == code, e.value
    assert e.value.hint
    return e.value


def kept_in(home: Path, tenant: str, relative: str = "q3/orders.ipynb") -> Path:
    """A notebook in `tenant`'s notebooks folder, made as JupyterLab or VS Code saves one."""
    notebook = home / "tenants" / tenant / "files" / "notebooks" / relative
    notebook.parent.mkdir(parents=True, exist_ok=True)
    notebook.write_text("{}", encoding="utf-8")
    return notebook


@pytest.fixture
def two(create) -> Path:
    """acme and beta: with no tenant named, toft could not choose (TENANT_REQUIRED)."""
    return create("acme", "beta")


def test_a_jupyterlab_notebook_in_betas_folder_opens_beta_with_no_argument(two, monkeypatch):
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(two, "beta")))
    s = toft.init()
    assert s.context.name == "beta" and toft.current().tenant == "beta"
    assert toft.init(tenant="beta").context.name == "beta"  # naming its own tenant is fine


def test_a_vs_code_notebook_takes_its_tenant_from_its_folder_too(two, monkeypatch):
    shell = SimpleNamespace(user_ns={"__vsc_ipynb_file__": str(kept_in(two, "acme"))})
    monkeypatch.setitem(sys.modules, "IPython", SimpleNamespace(get_ipython=lambda: shell))
    assert toft.init().context.name == "acme"


def test_asking_such_a_notebook_for_another_tenant_is_tenant_mismatch(two, monkeypatch):
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(two, "beta")))
    e = refused(lambda: toft.init(tenant="acme"), "TENANT_MISMATCH")
    assert "beta" in e.message and "acme" in e.message
    assert "toft.init()" in e.hint and "toft --tenant acme notebook start" in e.hint
    refused(lambda: toft.init(tenant="personal"), "TENANT_MISMATCH")
    s = toft.init()
    refused(lambda: toft.use(tenant="acme"), "TENANT_MISMATCH")  # before its first call too
    assert s.context.name == "beta"


def test_personal_notebooks_belong_to_personal(two, monkeypatch):
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(two, "personal", "ideas.ipynb")))
    assert toft.init().context.name == "personal"
    refused(lambda: toft.init(tenant="acme"), "TENANT_MISMATCH")


@pytest.mark.parametrize(
    "where",
    ["files/work/orders.ipynb", "files/notebooks-old/orders.ipynb", "catalogs/orders.ipynb"],
)
def test_a_notebook_kept_elsewhere_in_a_tenant_chooses_as_any_script_does(two, monkeypatch, where):
    notebook = two / "tenants/beta" / where
    notebook.parent.mkdir(parents=True, exist_ok=True)
    notebook.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("JPY_SESSION_NAME", str(notebook))
    refused(toft.init, "TENANT_REQUIRED")
    assert toft.init(tenant="acme").context.name == "acme"


def test_a_notebook_outside_toft_home_chooses_as_any_script_does(two, monkeypatch, tmp_path):
    monkeypatch.setenv("JPY_SESSION_NAME", str(tmp_path / "elsewhere.ipynb"))
    refused(toft.init, "TENANT_REQUIRED")
    assert toft.init(tenant="beta").context.name == "beta"


def test_a_new_notebook_not_saved_yet_belongs_to_the_folder_it_will_be_saved_in(two, monkeypatch):
    folder = kept_in(two, "beta").parent
    monkeypatch.setenv("JPY_SESSION_NAME", str(folder / "Untitled.ipynb"))
    assert toft.init().context.name == "beta"


def test_toft_tenant_naming_another_tenant_than_the_folder_is_a_mismatch(two, monkeypatch):
    """The notebook and the process disagree: neither wins, and the hint says how to agree."""
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(two, "beta")))
    monkeypatch.setenv("TOFT_TENANT", "acme")
    e = refused(toft.init, "TENANT_MISMATCH")
    assert "TOFT_TENANT" in e.hint and "toft --tenant beta notebook start" in e.hint
    refused(lambda: toft.init(tenant="beta"), "TENANT_LOCKED")  # the process is acme's


def test_a_kernel_for_the_folders_tenant_opens_it_and_refuses_another(two, monkeypatch):
    """What notebook.start gives its kernels and where it roots them agree."""
    monkeypatch.setenv("JPY_SESSION_NAME", str(kept_in(two, "beta")))
    monkeypatch.setenv("TOFT_TENANT", "beta")
    assert toft.init().context.name == "beta"
    refused(lambda: toft.init(tenant="acme"), "TENANT_MISMATCH")


def test_toft_environment_is_the_environment_when_none_is_named(two, monkeypatch):
    monkeypatch.setenv("TOFT_ENVIRONMENT", "dev")
    s = toft.init(tenant="acme")
    assert s.context.environment == "dev"
    assert toft.init(tenant="acme", environment="prod").context.environment == "prod"
    toft.use(environment="test")  # it locks nothing
    assert toft.current().environment == "test"
    monkeypatch.setenv("TOFT_ENVIRONMENT", "Not A Name")
    refused(lambda: toft.init(tenant="acme"), "INVALID_NAME")
