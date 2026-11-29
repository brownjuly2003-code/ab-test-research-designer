"""Keep the benchmark packer in the checkout without shipping it in wheels."""

from setuptools import setup
from setuptools.command.build_py import build_py


class RuntimeBuildPy(build_py):
    def find_package_modules(self, package, package_dir):
        return [
            module
            for module in super().find_package_modules(package, package_dir)
            if (module[0], module[1])
            != ("app.backend.app.evidence", "public_pilot_abx")
        ]


setup(cmdclass={"build_py": RuntimeBuildPy})
