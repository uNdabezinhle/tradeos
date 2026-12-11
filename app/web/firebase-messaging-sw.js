// Firebase Cloud Messaging service worker for web push.
// The deploy fills in the placeholders from FIREBASE_* settings; until then web
// push stays off and this file does nothing harmful.
importScripts('https://www.gstatic.com/firebasejs/10.12.2/firebase-app-compat.js');
importScripts('https://www.gstatic.com/firebasejs/10.12.2/firebase-messaging-compat.js');

const config = {
  apiKey: '__FIREBASE_API_KEY__',
  appId: '__FIREBASE_APP_ID__',
  messagingSenderId: '__FIREBASE_MESSAGING_SENDER_ID__',
  projectId: '__FIREBASE_PROJECT_ID__',
};

if (!config.apiKey.startsWith('__')) {
  firebase.initializeApp(config);
  firebase.messaging();
}
