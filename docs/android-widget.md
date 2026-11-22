# Android home-screen widget

The **TasksApp list** widget shows open tasks from **Daily (Today)**, a list, or a
project. Each widget keeps its own choice. Use the gear to change it after setup.
Tap a task to open its detail in TasksApp.

The widget follows the app's saved light/dark choice, or the system theme when no
choice is saved. Rows have separators and show due dates and repeat labels.

Unblocked tasks with no open subtasks have a completion button. With cloud sync
configured and network available, this calls the same versioned API completion
operation without opening TasksApp. Offline requests are saved for retry while
TasksApp is running or on the next launch. Without cloud setup, requests are
processed locally when TasksApp runs. A blocked task or a parent needing a completion
choice should be opened in the app. A stale version requires review.

## Build and add it

For the existing Windows toolchain, set `JAVA_HOME` to JDK 17 and `ANDROID_HOME`
to the installed SDK. Then run
`python tools/build_android.py --build-version 0.3.0 --build-number 4`.
The helper pins its compatibility handling to Flet 0.85.3, uses an installed NDK,
and adjusts a private copy of the Android Python runtime under `build/`.
It also includes the splash plugin in the temporary release dependencies so
the generated registration can compile. It launches no app or emulator.
After Python dependencies have been prepared successfully, `--cached-python`
can reuse them for an offline rebuild.

1. With the Flet, Flutter, and Android build prerequisites installed, run
   `flet build apk` from the repository root. For an upgrade, use the same signing
   key and package ID as the installed app, plus an appropriate build number.
   Install the APK as an update to preserve the app's local database.
2. Open TasksApp once so it can load its lists. Return to the home screen and add
   **TasksApp list** from your launcher’s widget picker.
3. Select **Daily (Today)** or one of your lists or projects. To show a different
   list, tap the gear on that widget.

## Verify on a device

- Add two widgets and choose different lists. Change one selection and confirm
  the other widget keeps its own list.
- Add enough open tasks to scroll, then rename and complete a task in TasksApp.
  Return to the home screen and check both widgets for the updated rows.
- Tap a task with TasksApp closed and while it is already running. Confirm the
  corresponding task detail opens.
- Pick an empty list, then delete the selected list in TasksApp or select a list
  which is subsequently removed. Check the empty or unavailable message and
  use the gear to choose a different list.

## Data and rebuilds

Flet's APK build includes the local Android plugin declared in `pyproject.toml`.
Python writes a private, read-only snapshot after a successful database commit
and when the app resumes. The Android widget refreshes when the snapshot changes.
Daily is recalculated on the next app resume or database change after midnight.
Task completion continues to happen inside TasksApp.
