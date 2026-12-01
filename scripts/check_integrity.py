#!/usr/bin/env python3
"""Offline source-tree integrity gate for the original Peleshaon application."""
from __future__ import annotations
from pathlib import Path
import sys
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
LOCALES = ("values", "values-ru", "values-uk", "values-de", "values-iw")

def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")

def check(cond: bool, message: str) -> None:
    if not cond:
        raise AssertionError(message)

def resource_keys(folder: str, module: str = "app") -> set[str]:
    root = ET.parse(ROOT / module / "src" / "main" / "res" / folder / "strings.xml").getroot()
    keys: list[str] = []
    for node in root:
        if node.tag in ("string", "plurals", "string-array"):
            name = node.get("name")
            if name:
                keys.append(f"{node.tag}:{name}")
    check(len(keys) == len(set(keys)), f"Duplicate resource keys in {module}/{folder}")
    return set(keys)

def format_args(text: str) -> list[tuple[int, str]]:
    # Android resources permit numbered arguments and implicit %s/%d; normalize both.
    out: list[tuple[int, str]] = []
    for match in re.finditer(r"%(?:([1-9][0-9]*)\$)?([sdf])", text):
        out.append((int(match.group(1)) if match.group(1) else len(out) + 1, match.group(2)))
    return sorted(out)

def check_format_args(module: str) -> None:
    base = ROOT / module / "src" / "main" / "res"
    defs = {}
    for locale in LOCALES:
        root = ET.parse(base / locale / "strings.xml").getroot()
        defs[locale] = {node.get("name"): format_args("".join(node.itertext()))
                        for node in root if node.tag == "string"}
    for locale in LOCALES[1:]:
        for key, arguments in defs["values"].items():
            check(defs[locale][key] == arguments,
                  f"{module}/{locale}/{key}: format arguments differ from default")

def main() -> None:
    resources = {folder: resource_keys(folder) for folder in LOCALES}
    for folder in LOCALES[1:]:
        missing = resources["values"] - resources[folder]
        extra = resources[folder] - resources["values"]
        check(not missing and not extra,
              f"{folder}: missing={sorted(missing)}, extra={sorted(extra)}")
    check_format_args("app")
    wear_resources = {folder: resource_keys(folder, "wear") for folder in LOCALES}
    for folder in LOCALES[1:]:
        missing = wear_resources["values"] - wear_resources[folder]
        extra = wear_resources[folder] - wear_resources["values"]
        check(not missing and not extra,
              f"wear/{folder}: missing={sorted(missing)}, extra={sorted(extra)}")
    check_format_args("wear")
    for module in ("app", "wear"):
        gradle = read(f"{module}/build.gradle.kts")
        check('applicationId = "app.niflaot.peleshaon"' in gradle,
              f"{module}: wrong applicationId (must match Niflaot phone/watch ID)")
        expected = "versionCode = 7" if module == "app" else "versionCode = 100007"
        check(expected in gradle, f"{module}: unexpected version (expected {expected})")
        # Google Play: new apps and updates must target API 36 on phones and API 35 on Wear OS.
        target = "targetSdk = 36" if module == "app" else "targetSdk = 35"
        check(target in gradle, f"{module}: Google Play target API requirement ({target})")
        check('signingConfigs.findByName("upload")' in gradle and ".jks" not in gradle,
              f"{module}: release must use the external upload key only")
        manifest = ET.parse(ROOT / module / "src" / "main" / "AndroidManifest.xml")
        namespace = "{http://schemas.android.com/apk/res/android}"
        app = manifest.getroot().find("application")
        check(app is not None and app.get(namespace + "label") == "@string/app_name",
              f"{module}: expected resource-based original app label")
    main_gradle = read("app/build.gradle.kts")
    check('applicationIdSuffix = ".qa"' in main_gradle and
          'create("qa")' in main_gradle,
          "Parallel QA build variant missing; do not require uninstalling old signed app")
    qa_manifest = read("app/src/qa/AndroidManifest.xml")
    check('android:label="PeleShaon QA"' in qa_manifest and
          'tools:replace="android:label"' in qa_manifest,
          "QA variant must use a distinguishable launcher label")
    engine = read("core/src/main/kotlin/app/mychitas/peleshaon/domain/ZmanimEngine.kt")
    service31 = read("core/src/main/kotlin/app/mychitas/peleshaon/domain/ZmanimService.kt")
    gradle31 = read("core/build.gradle.kts")
    check('api("com.kosherjava:zmanim:3.1.0")' in gradle31,
          "KosherJava 3.1.0 must remain pinned to audited version")
    check("ComprehensiveZmanimCalendar" in engine and
          "ZmanType.SOF_ZMAN_SHMA to z.shema" in engine and
          "shmaFrom(cal(date, city))" in engine and
          "private fun shmaFrom" in engine,
          "Shma deadline and alarm no longer share canonical 3.1.0 formula")
    check("calendar.tzaisBaalHatanya" in service31 and
          "calendar.tzaisGeonim8Point5Degrees" in service31 and
          "calendar.alosBaalHatanya" in service31,
          "Chabad 6° nightfall, 8.5° Shabbat end or 16.9° dawn missing")
    check("END_MIN" not in service31 and "sunset.plusMinutes(ZmanimEngine.END_MIN)" not in
          read("core/src/main/kotlin/app/mychitas/peleshaon/domain/KiddushLevana.kt"),
          "Fixed-minute Shabbat end fallback reintroduced")
    # City selection and permissions must fail closed until the user chooses coordinates.
    check("fun cityUnmatched(context: Context): Boolean = chosenCity(context) == null" in
          read("app/src/main/java/app/mychitas/peleshaon/Prefs.kt"),
          "Timezone-only state must never enable geographical calculations")
    phone_manifest = read("app/src/main/AndroidManifest.xml")
    check("android.permission.SCHEDULE_EXACT_ALARM" in phone_manifest and
          "android.permission.USE_EXACT_ALARM" not in phone_manifest and
          "android.permission.ACCESS_FINE_LOCATION" not in phone_manifest and
          "android.permission.INTERNET" not in phone_manifest,
          "Permission-on-use/offline contract regressed")
    # Prevent writing an Int literal where CityOption expects Kotlin Double.
    selected = read("core/src/main/kotlin/app/mychitas/peleshaon/domain/UkraineCities.kt")
    selected_records = re.findall(
        r'CityOption\("[^"]+", "[^"]+", "[^"]+", (?:null|"[^"]*"), '
        r'(-?[0-9.]+), (-?[0-9.]+), "[^"]+", false,', selected
    )
    check(len(selected_records) == 140 and all("." in a and "." in b for a, b in selected_records),
          "Selected Ukrainian place coordinates must be 140 explicit Double literals")
    migration_tests = read("core/src/test/kotlin/app/mychitas/peleshaon/Zmanim31MigrationTest.kt")
    check('cityById("Europe/Berlin")' in migration_tests and
          "sevenReferenceCitiesAcrossAllFourSeasons" in migration_tests,
          "Missing Berlin or 7-city seasonal regression test")
    guard = read("core/src/main/kotlin/app/mychitas/peleshaon/alarm/ShabbatGuard.kt")
    check("LocalTime.of(14, 0)" not in guard and "LocalTime.of(23, 0)" not in guard,
          "Invented polar quiet-time cutoffs reappeared")
    prefs = read("app/src/main/java/app/mychitas/peleshaon/Prefs.kt")
    check("fun migrateKashrut" in prefs and "remove(\"kashrut_hours\")" in prefs,
          "Legacy configurable kashrut settings survived migration")
    check("for (suffix in listOf(" in prefs and '.remove("wake_mode_$id")' in prefs,
          "Custom alarms could inherit deleted settings")
    scheduler = read("app/src/main/java/app/mychitas/peleshaon/alarm/AlarmScheduler.kt")
    check("includeSnooze = true" in scheduler and "AlarmClockInfo(triggerMillis, showIntent)" in scheduler,
          "Alarm cancel/showIntent regression")
    check("Prefs.kashrutHours" not in scheduler and "KashrutPolicy.deadline" in scheduler,
          "Kashrut must always use exactly six hours")
    service = read("app/src/main/java/app/mychitas/peleshaon/alarm/AlarmRingService.kt")
    check("private var activeSession:" in service and "EXTRA_SESSION" in service and
          "startActivity(fullScreenIntent)" not in service and "pendingAlarms.enqueue(" in service,
          "Ringing-session isolation or background launch regression")
    check("private fun isQuietNow" in service and "nextQuietStart" in service,
          "Shabbat protection missing in the ringing service")
    check("getQuietStart(today, cityName, lat, lon, zoneId, earlyShabbatMinutes)" in guard,
          "Early Friday silence not used by ShabbatGuard")
    cal = read("app/src/main/java/app/mychitas/peleshaon/ui/CalendarSheet.kt")
    check("ZmanimEngine.havdalahOn(date, city)" in cal and
          "CandleTransition.BEFORE_SUNSET" in cal and
          "ZmanimEngine.END_MIN" not in cal,
          "Calendar candle/havdalah transition regression")
    check("fun candleMinutesFor(cityName: String)" in engine,
          "Local candle-minute policy missing")
    wear = read("wear/src/main/java/app/mychitas/peleshaon/wear/WearActivity.kt")
    check("WatchRing(cityNow, half, halfItems, next)" in wear,
          "Wear halachic half-day ring regression")
    check("selectedCity" in wear and "Minhag" not in wear,
          "Wear OS city selector missing, or the removed community choice came back")
    # Community choice was removed (owner, 25.11.2026): everything follows the Alter Rebbe.
    check("enum class Minhag" not in engine and "Minhag" not in service31,
          "Community (minhag) selection reintroduced")
    check("minchaGedolaAlterRebbe" in service31 and "MINCHA_GEDOLA_AR" in engine,
          "Alter Rebbe mincha gedola (greater of half proportional hour or 30 minutes) missing")
    check("TZAIT_ALTER_REBBE_ZENITH = 97.0" in service31 and "TZAIT_AR" in engine,
          "Alter Rebbe nightfall at 7 degrees missing")
    check("TZAIT_85 to z.shabbatEnd" in engine,
          "Daily nightfall at 8.5 degrees (next to 7 degrees) missing")
    # Help articles (res/raw) must exist in every app language with the same section count.
    raw_base = ROOT / "app" / "src" / "main" / "res"
    for article in sorted(p.name for p in (raw_base / "raw").glob("*.txt")):
        counts = {}
        for locale in LOCALES:
            path = raw_base / locale.replace("values", "raw") / article
            check(path.exists(), f"Help article {article} missing in {path.parent.name}")
            counts[locale] = sum(1 for l in path.read_text(encoding="utf-8").splitlines() if l.startswith("## "))
        check(len(set(counts.values())) == 1, f"Help article {article}: section counts differ {counts}")
    print(f"OK: phone {len(resources['values'])} keys, Wear {len(wear_resources['values'])} keys × {len(LOCALES)} languages")
    print("OK: upstream package/manifest, Shma formula, alarm isolation, polar fallback")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"INTEGRITY ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
