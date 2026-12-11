# Push notifications (Firebase Cloud Messaging)

Alerts can go to phones (Android / iOS) and browsers as push notifications, alongside the inbox, email and Telegram. Push is a new channel in Settings → Alerts, on by default once a device is registered. Fills are off by default (they're too frequent for scalpers); everything else is on.

## Server

1. Create a Firebase project. Under Project settings → Service accounts, generate a private key.
2. Set `FCM_SERVICE_ACCOUNT_JSON` to that JSON (inline) or to a file path on the server. The API mints its own OAuth access tokens (JWT bearer grant, cached about an hour) and sends with the FCM HTTP v1 API.
3. Dead tokens (`UNREGISTERED`) are deleted automatically. Each user keeps up to 10 devices; a token that moves to another account is reassigned.

## App

The Firebase web config is passed at build time; without it push is simply off:

```
flutter build web --release \
  --dart-define=FIREBASE_API_KEY=... --dart-define=FIREBASE_APP_ID=... \
  --dart-define=FIREBASE_MESSAGING_SENDER_ID=... --dart-define=FIREBASE_PROJECT_ID=... \
  --dart-define=FIREBASE_VAPID_KEY=...   # web push certificate (Cloud Messaging tab)
```

- **GitHub deploy:** set repository *variables* (not secrets) `FIREBASE_API_KEY`, `FIREBASE_WEB_APP_ID`, `FIREBASE_MESSAGING_SENDER_ID`, `FIREBASE_PROJECT_ID`, `FIREBASE_VAPID_KEY`. The build passes them through and fills `web/firebase-messaging-sw.js`. These are public client identifiers, not credentials. The workflow change is on `test/integration`; GitHub only uses a manually-run workflow's file from the branch you pick, so run it from `test/integration` (or merge the workflow to `main`).
- **Android:** build with the Android app's `FIREBASE_APP_ID`.
- **iOS:** additionally needs an APNs key uploaded to Firebase and the Push Notifications capability in Xcode.

On launch the app asks for permission, registers the token (`POST /api/v1/notifications/push/devices/`) and re-registers when the token rotates.
