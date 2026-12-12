// Public keys trusted for the signed `user_claims` (see userClaims.js and backend/users/user_claims.py).
//
// PRODUCTION: the public key of the server's USER_CLAIMS_PRIVATE_KEY, kid = its fingerprint (first 16
// hex chars of SHA-256 over the DER SubjectPublicKeyInfo). Android release builds FAIL while the
// placeholder is here (checkUserClaimsProductionKey in android/app/build.gradle).
//
// DEV: accepted only when __DEV__ is true (Metro dev builds). Release bundles are built with
// __DEV__ = false, so Metro removes the branch and the dev key is not shipped. The typeof check keeps
// this file loadable by the Node tests, where __DEV__ is not defined.

// >>> PRODUCTION PUBLIC KEYS >>>
export const PRODUCTION_PUBLIC_KEYS = [
  // __PASTE_PRODUCTION_PUBLIC_KEY__ : replace this line with the server's key, e.g.
  // { kid: '0123456789abcdef', pem: `-----BEGIN PUBLIC KEY-----\n...\n-----END PUBLIC KEY-----` },
];
// <<< PRODUCTION PUBLIC KEYS <<<

let trusted = PRODUCTION_PUBLIC_KEYS;

if (typeof __DEV__ !== 'undefined' && __DEV__) {
  // Local development only: matches C:\Users\SACHIN\.minicrm-dev-keys and USER_CLAIMS_KID=dev-1 in
  // the local backend .env. Never configure this key on the server.
  trusted = [...PRODUCTION_PUBLIC_KEYS, {
    kid: 'dev-1',
    pem: `-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAtgGzwjjqF5FEo1Mz/kAh
/C8pX/h2eJEM2qWsaKSBfebFOL6tRePBN0Cg86F6CMtlxBjfDJOnXudvQqhjjoib
PDfnGOZAoOhWmNp4GjdPHCjzQI5DrqbNUcM2Q3N2OSNsi/ueVhGIWTvORKnInWUF
sK6JbqZE4tsdjYGEm6Aw8MHK1RA+ApanvauYuITUCRjsx1/IaOyU/7cofyhoLVW8
whZSlA+X7La0Q0vpt6Fb8iTb924DJDha0DJoIt8vS45/4srWzFuMOZOAeGv7mEpz
cuS6Og66Oxxxv/+zkk87wgzxd0NvCEX38fsxxstnEJ4mZh8N/Txt/cD1mCj9f4p9
5U9NS4l42IXSN2RZONQsYJfH7UUc7+ByPd6t6juCU+O6rpld77EBvC3j1bDoYl3S
oPEJXXAr8DgdrFEGAaHf37rt5UaLWc6xkba3c9M/FLy1suNLj6G+vQse9IDH7uil
i9CRm7dtQ5ZqrAigVC47wPNcksYmztx4PSOAOFCrj/4lAgMBAAE=
-----END PUBLIC KEY-----`,
  }];
}

export const TRUSTED_PUBLIC_KEYS = trusted;
