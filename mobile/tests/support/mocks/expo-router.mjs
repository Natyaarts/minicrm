// expo-router mock: navigation calls are recorded in globalThis.__routerCalls
globalThis.__routerCalls ??= [];
export const router = {
  replace: (to) => { globalThis.__routerCalls.push(['replace', to]); },
  push: (to) => { globalThis.__routerCalls.push(['push', to]); },
};
