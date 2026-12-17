export function requestId() {
  if (crypto.randomUUID) return crypto.randomUUID()
  // HTTP trial sites still have getRandomValues.
  const b = crypto.getRandomValues(new Uint8Array(16))
  b[6] = (b[6] & 15) | 64
  b[8] = (b[8] & 63) | 128
  const hex = Array.from(b, x => x.toString(16).padStart(2, '0')).join('')
  return hex.replace(/(.{8})(....)(....)(....)(.*)/, '$1-$2-$3-$4-$5')
}
