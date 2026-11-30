# DayGlass Android — Сборка APK за 5 минут

Это минималистичное нативное Android-приложение (~4 МБ), которое:
1. Открывается по 1-тап ссылке `dayglass://bind?api=...&token=...` прямо из Telegram Mini App.
2. Автоматически привязывает аккаунт и вызывает системное окно **«Добавить виджет на главный экран?»**.
3. Обновляет виджет в фоне каждые 30 минут через `WorkManager` (и мгновенно по тапу на шапку виджета).

## Как собрать APK в Android Studio (Windows)
1. Создай новый проект в Android Studio: **Empty Views Activity**, язык **Kotlin**, package name: `com.dayglass.widget`, Min SDK: `26` (Android 8.0+).
2. Добавь в `app/build.gradle.kts` зависимости из файла `dependencies_snippet.gradle.kts`:
   - `androidx.work:work-runtime-ktx:2.9.1`
   - `com.squareup.okhttp3:okhttp:4.12.0`
3. Скопируй содержимое папки `src/main/` из этого архива в `app/src/main/` своего проекта (с заменой).
4. В Android Studio нажми **Build → Generate Signed Bundle / APK → APK** (создай новый keystore, запомни пароль).
5. Перешли готовый `app-release.apk` в чат со своим ботом и ответь на него командой `/setapk` — бот сразу начнёт выдавать приложение пользователям.
