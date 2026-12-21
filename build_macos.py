"""Build a macOS application bundle and a DMG with Nuitka."""
import argparse
import json
import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'src' / 'airport_canvas'
BUILD = ROOT / 'build'
RELEASE = ROOT / 'release'
APP_NAME = 'Airport Canvas'
BUNDLE_ID = 'io.github.rxlx-china.AirportCanvas'
DOCUMENT_TYPE = BUNDLE_ID + '.project'
ICON_SIZES = (16, 32, 128, 256, 512)


def make_icns(png, name):
    """Convert a square PNG into BUILD/<name>.icns with the system tools."""
    iconset = BUILD / f'{name}.iconset'
    shutil.rmtree(iconset, ignore_errors=True)
    iconset.mkdir(parents=True)
    for size in ICON_SIZES:
        for scale in (1, 2):
            suffix = '' if scale == 1 else '@2x'
            pixels = str(size * scale)
            subprocess.run(['sips', '-z', pixels, pixels, str(png), '--out',
                            str(iconset / f'icon_{size}x{size}{suffix}.png')],
                           check=True, stdout=subprocess.DEVNULL)
    target = BUILD / f'{name}.icns'
    subprocess.run(['iconutil', '-c', 'icns', str(iconset), '-o', str(target)], check=True)
    return target


def register_documents(app, document_icon, version):
    """Declare the .ACP project type so Finder opens projects with the app."""
    plist_path = app / 'Contents' / 'Info.plist'
    info = plistlib.loads(plist_path.read_bytes())
    shutil.copy2(document_icon, app / 'Contents' / 'Resources' / document_icon.name)
    info.update(
        CFBundleDisplayName=APP_NAME,
        CFBundleShortVersionString=version,
        NSHighResolutionCapable=True,
        NSHumanReadableCopyright='GPL-3.0-only',
        CFBundleDocumentTypes=[dict(
            CFBundleTypeName='Airport Canvas Project',
            CFBundleTypeRole='Editor',
            CFBundleTypeIconFile=document_icon.name,
            LSHandlerRank='Owner',
            LSItemContentTypes=[DOCUMENT_TYPE],
        )],
        UTExportedTypeDeclarations=[dict(
            UTTypeIdentifier=DOCUMENT_TYPE,
            UTTypeDescription='Airport Canvas Project',
            UTTypeIconFile=document_icon.name,
            UTTypeConformsTo=['public.json'],
            UTTypeTagSpecification={'public.filename-extension': ['acp']},
        )],
    )
    plist_path.write_bytes(plistlib.dumps(info))


def make_dmg(app, target):
    staging = BUILD / 'dmg'
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    # ditto keeps the bundle's symlinks, extended attributes and signature intact.
    subprocess.run(['ditto', str(app), str(staging / app.name)], check=True)
    (staging / 'Applications').symlink_to('/Applications')
    target.unlink(missing_ok=True)
    subprocess.run(['hdiutil', 'create', '-volname', APP_NAME, '-srcfolder', str(staging),
                    '-ov', '-format', 'UDZO', str(target)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--app-only', action='store_true', help='Skip the DMG.')
    parser.add_argument('--sign-identity', default='-',
                        help='codesign identity. The default "-" signs ad hoc.')
    args = parser.parse_args()
    if sys.platform != 'darwin':
        parser.error('Run this script on macOS. Use build_windows.py on Windows.')
    version = json.loads((SOURCE / 'VERSION.json').read_text(encoding='utf8'))['version']
    config = json.loads((SOURCE / 'RELEASE_MANIFEST.json').read_text(encoding='utf8'))
    assets = [name for name in config['files']
              if Path(name).suffix.lower() in {'.acp', '.csv', '.png', '.qm', '.ttf'}]
    assets += ['USER_GUIDE.md', 'SOFTWARE_OVERVIEW.md', 'CHANGELOG.md', 'QUICK_START.md', 'QUICK_START_EN.md',
               'FEATURES.md', 'FEATURES_EN.md', 'VERSION.json', 'LICENSE.md']
    BUILD.mkdir(exist_ok=True)
    app_icon = make_icns(SOURCE / 'AirportCanvas.png', 'AirportCanvas')
    document_icon = make_icns(SOURCE / 'AirportCanvasProject-1024.png', 'AirportCanvasProject')
    # Homebrew and python.org builds ship no static libpython; link the shared one.
    command = [sys.executable, '-m', 'nuitka', '--mode=app', '--enable-plugin=pyside6', '--static-libpython=no',
               f'--macos-app-icon={app_icon}', f'--macos-app-name={APP_NAME}',
               f'--macos-signed-app-name={BUNDLE_ID}', f'--macos-app-version={version}',
               '--macos-app-category-type=public.app-category.graphics-design',
               f'--product-name={APP_NAME}', '--company-name=刃下狼血', f'--product-version={version}.0.0',
               '--output-filename=AirportCanvas', f'--output-dir={BUILD}',
               f'--report={BUILD / "nuitka-report-macos.xml"}',
               # Nuitka's downloadable ccache is x86_64 only and cannot drive the arm64 toolchain.
               '--disable-ccache']
    command.extend(f'--include-module={name}' for name in config['dynamic_imports'])
    command.extend(f'--include-data-files={name}={name}' for name in assets)
    command.append(f'--include-data-files={ROOT / "COPYING"}=COPYING')
    command.append('gui.py')
    built = BUILD / 'gui.app'
    shutil.rmtree(built, ignore_errors=True)
    # Apple's strip, codesign and install_name_tool must win over look-alikes such as conda's cctools port.
    environment = dict(os.environ, PATH='/usr/bin:/bin:' + os.environ.get('PATH', ''))
    subprocess.run(command, cwd=SOURCE, check=True, env=environment)
    if not (built / 'Contents' / 'MacOS' / 'AirportCanvas').is_file():
        raise SystemExit(f'Build did not produce {built}')
    register_documents(built, document_icon, version)
    # Info.plist changed after Nuitka signed the bundle, so the signature must be redone.
    subprocess.run(['codesign', '--force', '--deep', '--sign', args.sign_identity, str(built)], check=True)
    RELEASE.mkdir(exist_ok=True)
    app = RELEASE / f'{APP_NAME}.app'
    shutil.rmtree(app, ignore_errors=True)
    subprocess.run(['ditto', str(built), str(app)], check=True)
    print(f'Built {app}')
    if not args.app_only:
        dmg = RELEASE / f'AirportCanvas_{version}_macOS_{platform.machine()}.dmg'
        make_dmg(app, dmg)
        print(f'Built {dmg}')


if __name__ == '__main__':
    main()
