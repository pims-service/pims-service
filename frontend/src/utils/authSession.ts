// Shared by LoginPage and RegisterPage (sign-up logs the new participant straight in).

export interface AuthUser {
  role: string;
  username: string;
  full_name?: string;
  has_completed_sociodemographic: boolean;
  due_milestone?: string | null;
  is_disqualified?: boolean;
}

export interface AuthResponse {
  access: string;
  refresh: string;
  user?: AuthUser;
}

/** Saves the tokens and user info the rest of the app reads from localStorage. */
export function storeAuthSession(data: AuthResponse): void {
  localStorage.setItem('access_token', data.access);
  localStorage.setItem('refresh_token', data.refresh);
  if (data.user) {
    localStorage.setItem('user_role', data.user.role);
    localStorage.setItem('user_full_name', data.user.full_name || data.user.username);
    localStorage.setItem('has_completed_sociodemographic', String(data.user.has_completed_sociodemographic));
    localStorage.setItem('due_milestone', data.user.due_milestone || '');
    localStorage.setItem('is_disqualified', String(data.user.is_disqualified || false));
  }
}

/** Where a freshly logged-in user should land, based on role and onboarding status. */
export function postLoginPath(user: AuthUser): string {
  if (user.role === 'Admin') return '/admin';
  if (user.is_disqualified) return '/dashboard';
  if (user.has_completed_sociodemographic === false || user.due_milestone === 'SIGNUP') return '/sociodemographic';
  return '/dashboard';
}
