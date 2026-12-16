"""Show the courier in the same scene preview used for custom rigs."""
import argparse
from pathlib import Path
from shutil import copyfile
from idle import export
from idle_demo import example


def demo(folder):
    path = example(folder/"courier")
    export(path,folder/"motion",face="both")
    copyfile(folder/"motion/scene.gif", folder/"scene.gif")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out", type=Path, required=True)
    folder = cli.parse_args().out
    if folder.exists():
        cli.error("Choose a new output directory")
    demo(folder)
