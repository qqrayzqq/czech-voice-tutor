// Called only for an explicit form submission; rendering an enabled setting is not consent.
export function reminderPermissionPatch(current, next) {
  const patch = Object.fromEntries(Object.entries(next)
    .filter(([key, value]) => JSON.stringify(value) !== JSON.stringify(current?.[key])));
  if (next.enabled && typeof current?.permission_version === 'string'
    && (patch.enabled === true || current.permission_granted === false)) {
    patch.enabled = true;
    patch.permission_version = current.permission_version;
    if (Number.isSafeInteger(current.revision)) patch.expected_revision = current.revision;
    if (['ru', 'uk', 'en'].includes(current.permission_language)) {
      patch.permission_language = current.permission_language;
    }
  }
  return patch;
}
