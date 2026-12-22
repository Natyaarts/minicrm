import { AppState, AppStateStatus, NativeModules, Platform } from 'react-native';
import client from '../api/client';

/**
 * Festival launcher icons (Android). The server says which icon is wanted (GET app-config/ ->
 * {"icon": "<Name>"}, scheduled in Django admin); the native AppIcon module switches the
 * <activity-alias>. Switching only happens while the app is in the background, because some
 * launchers close or restart the app when its launcher entry changes.
 * Any failure (offline, timeout, bad response, unknown name) keeps the current icon.
 */

const FETCH_TIMEOUT_MS = 5000;

let initialized = false;
let wantedIcon: string | null = null;

function configUrl(): string {
  const base = String(client.defaults.baseURL || '');
  return `${base.replace(/\/+$/, '')}/app-config/`;
}

async function fetchWantedIcon(): Promise<void> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
  try {
    // Plain fetch on purpose: no auth token, no axios 401/403 interceptors
    const res = await fetch(configUrl(), { signal: controller.signal });
    if (!res.ok) return;
    const data = await res.json();
    if (data && typeof data.icon === 'string' && data.icon) {
      wantedIcon = data.icon;
    }
  } catch {
    // offline / timeout / invalid JSON: keep whatever we had
  } finally {
    clearTimeout(timer);
  }
}

async function applyWantedIcon(): Promise<void> {
  const AppIcon = NativeModules.AppIcon;
  if (!AppIcon || !wantedIcon) return;
  try {
    const current: string = await AppIcon.getIcon();
    if (current !== wantedIcon) {
      // Native side rejects unknown names (APP_ICON_UNKNOWN), which is ignored here
      await AppIcon.setIcon(wantedIcon);
    }
  } catch {
    // keep the current icon
  }
}

export function initAppIcon(): void {
  if (initialized) return;
  if (Platform.OS !== 'android' || !NativeModules.AppIcon) return;
  initialized = true;

  fetchWantedIcon();

  AppState.addEventListener('change', (state: AppStateStatus) => {
    if (state === 'background') {
      applyWantedIcon();
    } else if (state === 'active') {
      // Re-check on resume so a schedule change is picked up without a cold start
      fetchWantedIcon();
    }
  });
}
