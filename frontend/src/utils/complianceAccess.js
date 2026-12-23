/**
 * Shared Compliance & Legal + Case Manager Portal access helpers.
 */

export function isComplianceOrLegalUser(user) {
  if (!user || typeof user !== 'object') return false;
  const userType = String(user.user_type || '').trim().toLowerCase();
  const rbacRole = String(user.rbac_role || '').trim().toLowerCase();
  const legacyRole = String(user.role || '').trim().toLowerCase();
  if (
    userType === 'client' ||
    userType === 'external' ||
    rbacRole === 'client' ||
    rbacRole === 'partner' ||
    legacyRole === 'client' ||
    legacyRole === 'partner'
  ) {
    return false;
  }

  const dept = String(user.department || '').trim().toLowerCase();
  const desig = String(user.designation || '').trim().toLowerCase();
  if (
    dept.includes('compliance') ||
    dept.includes('legal') ||
    rbacRole.includes('compliance') ||
    rbacRole.includes('legal') ||
    legacyRole.includes('compliance') ||
    legacyRole.includes('legal') ||
    desig.includes('compliance') ||
    desig.includes('legal')
  ) {
    return true;
  }

  const rawModules = Array.isArray(user.ui_modules) ? user.ui_modules : [];
  return (
    rbacRole !== 'admin_owner' &&
    rawModules.some((m) =>
      ['legal_archive', 'compliance_reports', 'case_manager_portal'].includes(
        String(m || '').trim().toLowerCase()
      )
    )
  );
}

export function hasCaseManagerPortalAccess(user) {
  if (!user || typeof user !== 'object') return false;
  const role = String(user.role || '').trim().toLowerCase();
  const rbacRole = String(user.rbac_role || '').trim().toLowerCase();
  const allowed = new Set([
    'case_manager',
    'case_manager_lead',
    'ops_head',
    'operations_head',
    'case_head',
  ]);
  return allowed.has(role) || allowed.has(rbacRole) || isComplianceOrLegalUser(user);
}

export function isAssignableCaseManager(user) {
  if (!user || typeof user !== 'object') return false;
  const status = String(user.status || 'active').trim().toLowerCase();
  if (['inactive', 'disabled', 'suspended', 'deleted', 'terminated'].includes(status)) {
    return false;
  }
  const userType = String(user.user_type || '').trim().toLowerCase();
  const role = String(user.role || '').trim().toLowerCase();
  const rbacRole = String(user.rbac_role || '').trim().toLowerCase();
  const nonAssignable = new Set([
    'client',
    'external',
    'partner',
    'admin',
    'admin_owner',
    'super_admin',
    'director',
  ]);
  if (nonAssignable.has(userType) || nonAssignable.has(role) || nonAssignable.has(rbacRole)) {
    return false;
  }
  return hasCaseManagerPortalAccess(user);
}

