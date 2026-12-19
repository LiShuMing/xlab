"""Offline unit tests for labs/vla-lab (no GPU, MuJoCo, or PyTorch required)."""

from __future__ import annotations

import ast
import importlib
import sys
import types
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = LAB_ROOT / "scripts"


class VlaOfflineTests(unittest.TestCase):
    def test_all_python_scripts_parse_and_avoid_undefined_io_mimsave(self) -> None:
        py_files = sorted(SCRIPTS_DIR.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 4)
        for path in py_files:
            with self.subTest(script=path.name):
                src = path.read_text(encoding="utf-8")
                tree = ast.parse(src, filename=str(path))
                for node in ast.walk(tree):
                    if (
                        isinstance(node, ast.Attribute)
                        and node.attr == "mimsave"
                        and isinstance(node.value, ast.Name)
                    ):
                        self.assertNotEqual(
                            node.value.id,
                            "io",
                            f"{path.name}:{node.lineno} calls undefined `io.mimsave`",
                        )

    def test_force_admittance_controller_math_with_stubbed_mujoco(self) -> None:
        """Verify gravity feedforward, tare, approach, contact compliance, and burr climb offline."""
        fake_mujoco = types.ModuleType("mujoco")
        fake_mujoco.mjtObj = types.SimpleNamespace(mjOBJ_BODY=1)
        fake_mujoco.MjModel = object
        fake_mujoco.mj_name2id = lambda _m, _t, name: 0 if name == "grinder_head" else 1

        fake_np = types.ModuleType("numpy")
        fake_np.ndarray = object
        fake_np.clip = lambda val, lo, hi: max(lo, min(hi, val))

        saved: dict[str, object] = {}
        stub_names = ("cv2", "imageio", "mujoco", "numpy", "pyarrow", "pyarrow.parquet")
        for mod_name in stub_names:
            saved[mod_name] = sys.modules.get(mod_name)
            if mod_name == "mujoco":
                sys.modules[mod_name] = fake_mujoco
            elif mod_name == "numpy":
                sys.modules[mod_name] = fake_np
            else:
                sys.modules[mod_name] = types.ModuleType(mod_name)
        sys.modules["pyarrow"].parquet = sys.modules["pyarrow.parquet"]  # type: ignore[attr-defined]

        try:
            sys.path.insert(0, str(SCRIPTS_DIR))
            try:
                mod = importlib.import_module("mujoco_force_blackbox")
                importlib.reload(mod)
            finally:
                sys.path.remove(str(SCRIPTS_DIR))

            class FakeGain:
                def __getitem__(self, key):
                    assert key == (2, 0)
                    return 260.0

            fake_model = types.SimpleNamespace(
                opt=types.SimpleNamespace(timestep=0.002, gravity=[0.0, 0.0, -9.81]),
                body_mass=[1.2, 0.2],
                actuator_gainprm=FakeGain(),
            )
            ctrl = mod.ForceAdmittanceController(fake_model, target_force_n=15.0)
            self.assertAlmostEqual(ctrl.tip_weight_n, 0.2 * 9.81, places=5)
            self.assertAlmostEqual(ctrl.z_grav_ff, 1.4 * 9.81 / 260.0, places=5)

            # Free-space hover (fz == +tip_weight_n => fn_raw == 0) moves downward.
            cmd_approach = ctrl.compute_cmd_z(fx=0.0, fz=ctrl.tip_weight_n, qvel_z=0.0)
            self.assertFalse(ctrl.contacted)
            self.assertLess(ctrl.z_ref, 0.0)
            self.assertAlmostEqual(cmd_approach, ctrl.z_ref + ctrl.z_grav_ff, places=5)

            # High upward contact force triggers contact state and upward compliance retraction.
            z_before = ctrl.z_ref
            for _ in range(8):
                ctrl.compute_cmd_z(fx=0.0, fz=ctrl.tip_weight_n - 40.0, qvel_z=0.0)
            self.assertTrue(ctrl.contacted)
            self.assertGreater(ctrl.z_ref, z_before)

            # High lateral tangential drag triggers burr climb.
            z_pre_climb = ctrl.z_ref
            for _ in range(8):
                ctrl.compute_cmd_z(fx=30.0, fz=ctrl.tip_weight_n - 15.0, qvel_z=0.0)
            self.assertGreater(ctrl.z_ref, z_pre_climb)
        finally:
            sys.modules.pop("mujoco_force_blackbox", None)
            for mod_name, prev in saved.items():
                if prev is None:
                    sys.modules.pop(mod_name, None)
                else:
                    sys.modules[mod_name] = prev  # type: ignore[assignment]


if __name__ == "__main__":
    unittest.main()
