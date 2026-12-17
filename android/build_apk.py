"""Build the OTP Grabber phone app (Android) without Gradle or Android Studio.

Needs the Android SDK (build-tools + a platform) and a JDK 17+. Both are found automatically
in the usual places; set ANDROID_HOME / JAVA_HOME to override.

    python android/build_apk.py            -> assets/otp-grabber-phone.apk

The app is signed with a key kept in %APPDATA%/OTP Grabber/android, created on first build.
Keep that folder: Android only installs an update over the old app if the key is the same.
"""

from __future__ import annotations

import glob
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
OUT = PROJECT / "assets" / "otp-grabber-phone.apk"
KEY_DIR = Path(os.environ.get("APPDATA", Path.home())) / "OTP Grabber" / "android"
TEST = False
MIN_SDK, TARGET_SDK = 26, 36
VERSION_CODE, VERSION_NAME = 9, "2.4"

ACCENT = "#3ddc97"
DARK = "#14161b"


def fail(msg: str):
    print(f"build_apk: {msg}", file=sys.stderr)
    sys.exit(1)


def find_sdk() -> Path:
    for p in (os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
              Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk"):
        if p and (Path(p) / "build-tools").is_dir():
            return Path(p)
    fail("Android SDK not found. Install Android Studio or the command-line tools, or set ANDROID_HOME.")


def newest(paths):
    def key(p):
        return [int(x) if x.isdigit() else 0 for x in Path(p).name.replace("android-", "").split(".")]
    paths = sorted(paths, key=key)
    return Path(paths[-1]) if paths else None


def find_jdk() -> Path:
    candidates = []
    if os.environ.get("JAVA_HOME"):
        candidates.append(os.environ["JAVA_HOME"])
    javac = shutil.which("javac")
    if javac:
        candidates.append(str(Path(javac).resolve().parent.parent))
    for pattern in (r"C:\Program Files\Android\Android Studio*\jbr",
                    r"C:\Program Files\Java\jdk*", r"C:\Program Files\Eclipse Adoptium\jdk*",
                    r"C:\Program Files\Microsoft\jdk*", r"C:\Program Files\Zulu\zulu*",
                    r"C:\Program Files\JetBrains\*\jbr", str(Path.home() / ".jdks" / "*")):
        candidates += sorted(glob.glob(pattern), reverse=True)
    for c in candidates:
        if (Path(c) / "bin" / "javac.exe").exists() or (Path(c) / "bin" / "javac").exists():
            return Path(c)
    fail("No Java JDK found. Install one (for example Eclipse Temurin 21) or set JAVA_HOME.")


def run(*cmd, **kw):
    result = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if result.returncode:
        fail(f"{Path(str(cmd[0])).name} failed:\n{result.stdout}\n{result.stderr}")
    return result


def make_icons(res: Path):
    """Adaptive launcher icon (green tile, three dark dots) plus plain PNGs for old Android."""
    from PIL import Image, ImageDraw

    def dots(size: int, scale: float) -> Image.Image:
        big = size * 4
        img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        r, cy = int(big * 0.1 * scale), big // 2
        for i in (-1, 0, 1):
            cx = big // 2 + int(i * big * 0.25 * scale)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=DARK)
        return img.resize((size, size), Image.Resampling.LANCZOS)

    def tile(size: int) -> Image.Image:
        big = size * 4
        img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        ImageDraw.Draw(img).rounded_rectangle((4, 4, big - 5, big - 5), radius=big // 4, fill=ACCENT)
        img.alpha_composite(dots(size, 1.0).resize((big, big), Image.Resampling.LANCZOS))
        return img.resize((size, size), Image.Resampling.LANCZOS)

    for density, px in (("mdpi", 48), ("hdpi", 72), ("xhdpi", 96), ("xxhdpi", 144), ("xxxhdpi", 192)):
        folder = res / f"mipmap-{density}"
        folder.mkdir(parents=True)
        tile(px).save(folder / "ic_launcher.png")
        # Adaptive foreground is 108dp with the visible part in the middle 72dp (2/3).
        dots(px * 108 // 48, 2 / 3).save(folder / "ic_launcher_foreground.png")

    (res / "values").mkdir()
    (res / "values" / "colors.xml").write_text(
        f'<resources><color name="ic_launcher_background">{ACCENT}</color></resources>', encoding="utf-8")
    (res / "mipmap-anydpi-v26").mkdir()
    (res / "mipmap-anydpi-v26" / "ic_launcher.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '  <background android:drawable="@color/ic_launcher_background"/>\n'
        '  <foreground android:drawable="@mipmap/ic_launcher_foreground"/>\n'
        '  <monochrome android:drawable="@mipmap/ic_launcher_foreground"/>\n'
        '</adaptive-icon>\n', encoding="utf-8")


def signing_key(keytool: Path) -> tuple[Path, str]:
    KEY_DIR.mkdir(parents=True, exist_ok=True)
    store, pw_file = KEY_DIR / "otp-grabber.jks", KEY_DIR / "keystore-password.txt"
    if store.exists() and pw_file.exists():
        return store, pw_file.read_text(encoding="utf-8").strip()
    password = secrets.token_urlsafe(18)
    run(keytool, "-genkeypair", "-keystore", store, "-storetype", "PKCS12", "-storepass", password,
        "-alias", "otp-grabber", "-keyalg", "RSA", "-keysize", "3072", "-validity", "10000",
        "-dname", "CN=OTP Grabber")
    pw_file.write_text(password, encoding="utf-8")
    print(f"Created a signing key in {KEY_DIR} (keep this folder for future updates)")
    return store, password


def main():
    sdk, jdk = find_sdk(), find_jdk()
    tools = newest(glob.glob(str(sdk / "build-tools" / "*")))
    platform = newest(p for p in glob.glob(str(sdk / "platforms" / "android-*")) if Path(p, "android.jar").exists())
    if not tools or not platform:
        fail("The Android SDK is missing build-tools or a platform. Install them with sdkmanager.")
    android_jar = platform / "android.jar"
    exe = ".exe" if os.name == "nt" else ""
    java, javac, keytool = (jdk / "bin" / f"{n}{exe}" for n in ("java", "javac", "keytool"))
    print(f"SDK {sdk}  build-tools {tools.name}  {platform.name}  JDK {jdk}")

    with tempfile.TemporaryDirectory(prefix="otp-apk-") as tmp:
        tmp = Path(tmp)
        res, gen, classes, dex = tmp / "res", tmp / "gen", tmp / "classes", tmp / "dex"
        for d in (gen, classes, dex):
            d.mkdir()
        make_icons(res)
        (res / "raw").mkdir()
        # Same sound as the PC: your own assets/notification.mp3 if you added one, else the built-in chime.
        sound = PROJECT / "assets" / "notification.mp3"
        if not sound.exists():
            sound = PROJECT / "assets" / "chime.wav"
        shutil.copy(sound, res / "raw" / ("notification" + sound.suffix))

        run(tools / f"aapt2{exe}", "compile", "--dir", res, "-o", tmp / "res.zip")
        run(tools / f"aapt2{exe}", "link", "-o", tmp / "base.apk", "-I", android_jar,
            "--manifest", HERE / "AndroidManifest.xml", "--java", gen,
            "--min-sdk-version", MIN_SDK, "--target-sdk-version", TARGET_SDK,
            "--version-code", VERSION_CODE, "--version-name", VERSION_NAME, tmp / "res.zip")

        src = HERE / "src"
        if TEST:
            # A test build also treats notifications posted with `adb shell cmd notification post`
            # as WhatsApp ones, and logs what it reads to logcat.
            src = tmp / "src"
            shutil.copytree(HERE / "src", src)
            reader = next(src.rglob("NotificationReader.java"))
            code = reader.read_text(encoding="utf-8")
            assert "TEST_BUILD = false" in code
            reader.write_text(code.replace("TEST_BUILD = false", "TEST_BUILD = true"), encoding="utf-8")
        sources = [str(p) for p in src.rglob("*.java")] + [str(p) for p in gen.rglob("*.java")]
        run(javac, "--release", "11", "-encoding", "UTF-8", "-nowarn", "-Xlint:none",
            "-classpath", android_jar, "-d", classes, *sources)

        class_files = [str(p) for p in classes.rglob("*.class")]
        run(java, "-cp", tools / "lib" / "d8.jar", "com.android.tools.r8.D8", "--release",
            "--min-api", MIN_SDK, "--lib", android_jar, "--output", dex, *class_files)

        unsigned = tmp / "unsigned.apk"
        shutil.copy(tmp / "base.apk", unsigned)
        with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as z:
            z.write(dex / "classes.dex", "classes.dex")
        aligned = tmp / "aligned.apk"
        run(tools / f"zipalign{exe}", "-f", "-p", "4", unsigned, aligned)

        store, password = signing_key(keytool)
        OUT.parent.mkdir(exist_ok=True)
        run(java, "-jar", tools / "lib" / "apksigner.jar", "sign", "--ks", store, "--ks-pass", f"pass:{password}",
            "--ks-key-alias", "otp-grabber", "--min-sdk-version", MIN_SDK, "--out", OUT, aligned)
        run(java, "-jar", tools / "lib" / "apksigner.jar", "verify", OUT)
    for leftover in OUT.parent.glob("*.idsig"):
        leftover.unlink()
    print(f"Built {OUT} ({OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    # python build_apk.py [--test OUTPUT.apk]
    TEST = "--test" in sys.argv
    if TEST:
        OUT = Path(sys.argv[sys.argv.index("--test") + 1]).resolve()
    main()
