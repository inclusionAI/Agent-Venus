// Detect on the browser running the extension, not on the build/development host.
export function browserPlatform(value=globalThis.navigator?.userAgentData?.platform || globalThis.navigator?.platform || '') {
  const name=String(value).toLowerCase();
  if(/mac|darwin/.test(name))return 'mac';
  if(/win/.test(name))return 'windows';
  if(/android/.test(name))return 'android';
  if(/iphone|ipad|ios/.test(name))return 'ios';
  if(/linux/.test(name))return 'linux';
  return 'unknown';
}
