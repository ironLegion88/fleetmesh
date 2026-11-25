"""Generate the gRPC bindings during package builds."""

from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from setuptools import setup
from setuptools.command.build_py import build_py

ROOT = Path(__file__).resolve().parent
STUBS = ("inference_pb2", "inference_pb2_grpc")


class BuildPy(build_py):
    def run(self):
        super().run()
        destination = ROOT / "src" if self.editable_mode else Path(self.build_lib) / "fleetmesh"
        with TemporaryDirectory() as temporary:
            # The virtual path preserves the descriptor name and generated package imports.
            subprocess.run(
                [sys.executable, "-m", "grpc_tools.protoc", "-Ifleetmesh=src",
                 f"--python_out={temporary}", f"--grpc_python_out={temporary}", "src/inference.proto"],
                cwd=ROOT,
                check=True,
            )
            destination.mkdir(parents=True, exist_ok=True)
            for module in STUBS:
                name = f"{module}.py"
                shutil.copyfile(Path(temporary) / "fleetmesh" / name, destination / name)

    def find_package_modules(self, package, package_dir):
        modules = super().find_package_modules(package, package_dir)
        if package == "fleetmesh" and not self.editable_mode:
            return [entry for entry in modules if entry[1] not in STUBS]
        return modules

    def get_outputs(self, include_bytecode=True):
        outputs = super().get_outputs(include_bytecode)
        if not self.editable_mode:
            outputs.extend(str(Path(self.build_lib) / "fleetmesh" / f"{module}.py") for module in STUBS)
        return outputs


setup(cmdclass={"build_py": BuildPy})
