import importlib.util

from pathlib import Path
from types import ModuleType

import pytest

from megaloader.plugins.gofile import BUILTIN_SALT


SCRIPT = Path(__file__).resolve().parents[1] / "gofile_salt.py"


def load_gofile_salt() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gofile_salt", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gofile_salt = load_gofile_salt()


def token_script(tmp_path: Path, salt: str) -> Path:
    """A stand-in for wt.obf.js that hides the salt the way the real one does."""
    hidden = ",".join(str(ord(c)) for c in salt)
    path = tmp_path / "wt.obf.js"
    path.write_text(
        "function _sha256(s) { return 'digest:' + s.length; }\n"
        "function generateWT(token) {\n"
        f"  var salt = String.fromCharCode({hidden});\n"
        "  var bucket = Math.floor(Date.now() / 1000 / 14400).toString();\n"
        "  return _sha256(navigator.userAgent + '::' + navigator.language + '::'"
        " + token + '::' + bucket + '::' + salt);\n"
        "}\n"
    )
    return path


def test_matching_salt_passes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = gofile_salt.main(["--script", str(token_script(tmp_path, BUILTIN_SALT))])

    assert code == 0
    assert f"unchanged: {BUILTIN_SALT}" in capsys.readouterr().out


def test_rotated_salt_fails_with_the_new_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = gofile_salt.main(["--script", str(token_script(tmp_path, "9f3e1d2c4b5a"))])

    assert code == 1
    assert f"the plugin has {BUILTIN_SALT}, gofile.io serves 9f3e1d2c4b5a" in (
        capsys.readouterr().out
    )


def test_changed_token_format_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "wt.obf.js"
    path.write_text(
        "function _sha256(s) { return s; }\n"
        "function generateWT(token) { return _sha256(token + '::salt'); }\n"
    )

    with pytest.raises(RuntimeError, match="unexpected generateWT input"):
        gofile_salt.main(["--script", str(path)])
