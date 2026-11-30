export type Permission = 'RCOA' | 'ROCA';

const TOKEN_STORAGE_KEY = 'token';
const PERMISSIONS_STORAGE_KEY = 'permissions';

export const getStoredPermissions = (): Permission[] => {
  const rawPermissions = localStorage.getItem(PERMISSIONS_STORAGE_KEY);
  if (!rawPermissions) return [];

  try {
    const parsed = JSON.parse(rawPermissions) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (permission): permission is Permission => permission === 'RCOA' || permission === 'ROCA',
    );
  } catch {
    return [];
  }
};

export const isAuthenticated = () => Boolean(localStorage.getItem(TOKEN_STORAGE_KEY));

export const getDefaultRouteForPermissions = (permissions: Permission[]) =>
  permissions.includes('RCOA') || permissions.includes('ROCA') ? '/rcoa' : '/login';

export const setAuthSession = (token: string, permissions: Permission[]) => {
  localStorage.setItem(TOKEN_STORAGE_KEY, token);
  localStorage.setItem(PERMISSIONS_STORAGE_KEY, JSON.stringify(permissions));
};

export const clearAuthSession = () => {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  localStorage.removeItem(PERMISSIONS_STORAGE_KEY);
};

export const hasPermission = (permission: Permission) => {
  const permissions = getStoredPermissions();
  if (permission === 'RCOA') {
    return permissions.includes('RCOA') || permissions.includes('ROCA');
  }
  return permissions.includes(permission);
};
