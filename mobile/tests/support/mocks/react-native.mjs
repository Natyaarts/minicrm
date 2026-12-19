// Minimal react-native mock. The native module object is shared through globalThis so tests can swap
// its methods after CallManager captured it at import time.
globalThis.__nativeCallModule ??= {};

export const Platform = { OS: 'android', Version: 34, select: (o) => o.android ?? o.default };
export const NativeModules = { CallRecordingModule: globalThis.__nativeCallModule };
export class NativeEventEmitter {
  addListener() { return { remove() {} }; }
}
export const PermissionsAndroid = {
  PERMISSIONS: {},
  check: async () => true,
  requestMultiple: async () => ({}),
};
// Alert calls are recorded so tests can assert on them
globalThis.__alerts ??= [];
export const Alert = { alert(...args) { globalThis.__alerts.push(args); } };
globalThis.__appState ??= { currentState: 'active' };
export const AppState = {
  get currentState() { return globalThis.__appState.currentState; },
  addEventListener() { return { remove() {} }; },
};
// A type in RN, imported without `type` by CallManager; type stripping keeps the import, so export a value
export const Permission = undefined;
