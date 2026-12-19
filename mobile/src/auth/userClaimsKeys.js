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
  // Test/VAPT server (3.110.41.206.sslip.io), RSA-3072. kid = sha256(DER SPKI)[:16].
  {
    kid: 'af2797cc6c764f09',
    pem: `-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEA4s72c560apadu+NtuZ0K
l6nxLqxF49AQ353W7FkSYGvi/tRsWwWuoCV/pNg/FCpQyZc3CCYWSdaaPR/pAww1
z4k6H0S7CtL8alvQ6LUBA7Mo3Yb9x57KAL1IQ751qe95fGY94pZIctzPZiQchWEm
6N7h4TyapsaKuyjM+ASl2XEvrlDHLmhh/tcoN2upL5mt4RjOq7xIqbpJ38YdOA62
FqwMerp1NlnYGROjsatADlN9PclmL/VoxleOSqvVd99urJ+L+2XwJ7ZLh0wxs2Tx
iQ1QcSHN/oLSmJ+9f6PKco9paHzDei2Gjj8ruO93zf3b6DPsJ+I/ZuHip5PYd78p
zynsLJCjTxS7ezFGStxPiDpMeGpBnLflUNcdXm2KWZBnxKImKQPZi/Q1wbfKKHOW
F6yeDLfXrGlxrxIHolCCWC7ZE9JSC2HDqWiO/3DuMHn1ziOSxQ/YSu7thqyPezoZ
DQANsxxKBHnrG8cCHcljxHkAv98nb58bwqKgbOHu40lrAgMBAAE=
-----END PUBLIC KEY-----`,
  },
  // PRODUCTION server (natyaarts.org), RSA-3072. kid = sha256(DER SPKI)[:16].
  {
    kid: '7412bc2a6aeff0cd',
    pem: `-----BEGIN PUBLIC KEY-----
MIIBojANBgkqhkiG9w0BAQEFAAOCAY8AMIIBigKCAYEAmec2hrztoqbyArZ9wQmi
SO1zPfbpDOXYKSpvbsszk5xbwhELXwOJVe6pbVM5NKQphDBzItRD9dNTikbFAGiE
kIVyI6vUO1VA6z50GawvdEPGI+hxYqJm43Bmvod0MSRT92D7PR/F2IvAmp8n6cTt
qkadt0Tc23kceiwW371einHQGnrWM6N8QDjF+v528lCHbrSNcgpH3SbdEv+xpY7Q
OMn5D7ECXbMArU3JI5od7wW3vGc+ICUGcMyr6lq1bajjmRalgXNzaxwSgWO1tvtA
BpisBzlhFuhj80yd/0nBgnS+o8cRHN+JebCxoLYJsAsvlhigYeh+Hof4UBhk8Kyo
QXl/7FBMAsWlOFhhw5L+vJXwNgrC14sCLu035PuZRMRbFYU38tXjKDcnRyve3Fy5
92Jcv2jhD54hpZDBVRDzy8CGWOBOzlkVE3sn3dHy+uR4AWnj3aba5nweOeuIi82Q
giH28o+0tjLyB5OGvwrh045lEDqEK+1O4JrIZR6xBmbTAgMBAAE=
-----END PUBLIC KEY-----`,
  },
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
