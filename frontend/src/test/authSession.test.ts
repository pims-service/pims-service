import { describe, it, expect, beforeEach } from 'vitest';
import { storeAuthSession, postLoginPath } from '../utils/authSession';

const participant = {
  role: 'Participant', username: 'newbie', full_name: 'New Bie',
  has_completed_sociodemographic: false, due_milestone: 'SIGNUP', is_disqualified: false,
};

describe('authSession', () => {
  beforeEach(() => localStorage.clear());

  it('stores tokens and user info like login does', () => {
    storeAuthSession({ access: 'a', refresh: 'r', user: participant });
    expect(localStorage.getItem('access_token')).toBe('a');
    expect(localStorage.getItem('refresh_token')).toBe('r');
    expect(localStorage.getItem('user_role')).toBe('Participant');
    expect(localStorage.getItem('user_full_name')).toBe('New Bie');
    expect(localStorage.getItem('has_completed_sociodemographic')).toBe('false');
    expect(localStorage.getItem('due_milestone')).toBe('SIGNUP');
    expect(localStorage.getItem('is_disqualified')).toBe('false');
  });

  it('sends a brand-new participant to the onboarding questionnaire', () => {
    expect(postLoginPath(participant)).toBe('/sociodemographic');
  });

  it('routes admins, disqualified and onboarded users as before', () => {
    expect(postLoginPath({ ...participant, role: 'Admin' })).toBe('/admin');
    expect(postLoginPath({ ...participant, is_disqualified: true })).toBe('/dashboard');
    expect(postLoginPath({ ...participant, has_completed_sociodemographic: true, due_milestone: '' })).toBe('/dashboard');
  });
});
