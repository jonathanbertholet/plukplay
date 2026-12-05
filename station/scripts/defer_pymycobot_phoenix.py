"""Defer the pinned SDK's optional Phoenix LinuxCNC import until requested."""

from importlib.metadata import distribution


def main() -> None:
    sdk = distribution("pymycobot")
    if sdk.version != "3.9.7":
        raise RuntimeError(f"Review the Phoenix import workaround for pymycobot {sdk.version}")

    package_init = sdk.locate_file("pymycobot/__init__.py")
    source = package_init.read_text(encoding="utf-8")
    eager_import = "from pymycobot.mycobotpro630 import Phoenix\n"
    lazy_import = '''
def __getattr__(name):
    if name == "Phoenix":
        from pymycobot.mycobotpro630 import Phoenix
        return Phoenix
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

'''
    if lazy_import in source:
        return
    if source.count(eager_import) != 1:
        raise RuntimeError("The pinned pymycobot Phoenix import has changed")

    staged_init = package_init.with_suffix(".py.jetson")
    staged_init.write_text(source.replace(eager_import, lazy_import, 1), encoding="utf-8")
    staged_init.replace(package_init)


if __name__ == "__main__":
    main()
