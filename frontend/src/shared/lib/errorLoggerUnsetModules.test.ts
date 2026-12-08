/**
 * AUD-124: on a fresh project, 12 module pages read their one-per-project
 * record before anyone has set it up, got the coded "*_missing" 404 they
 * expect, and showed the set-up prompt. Each one still went into the bug-report
 * buffer as an error. They are expected state now; anything under them, and
 * any other status, is still recorded.
 */
import { beforeEach, describe, expect, it } from 'vitest';
import { clearErrorLog, getErrorLog, logApiError } from './errorLogger';

const PID = '4d023d53-3dbc-484f-9a27-ed40a1c96707';
const NOT_SET_UP = [
  `/v1/commitment-release/projects/${PID}/matrix`,
  `/v1/delivery-model/projects/${PID}/model`,
  `/v1/design-management/projects/${PID}/setup`,
  `/v1/engineering_brief/projects/${PID}/brief`,
  `/v1/project-governance/projects/${PID}/model`,
  `/v1/project_handbook/projects/${PID}/handbook`,
  `/v1/permits/projects/${PID}/roadmap`,
  `/v1/procurement-concept/projects/${PID}/concept`,
  `/v1/quality-concept/projects/${PID}/concept`,
  `/v1/site-prep/projects/${PID}/plan`,
  `/v1/staffing/projects/${PID}/plan`,
  `/v1/stakeholders/projects/${PID}/settings`,
];

describe('a module that is not set up yet', () => {
  beforeEach(() => clearErrorLog());

  it.each(NOT_SET_UP)('is not an error to report: %s', (path) => {
    logApiError(path, 404, 'missing');
    expect(getErrorLog()).toHaveLength(0);
  });

  it('is still reported when it fails some other way', () => {
    logApiError(NOT_SET_UP[0]!, 500, 'oops');
    expect(getErrorLog().length).toBeGreaterThanOrEqual(1);
  });

  it('does not hide a 404 underneath the record', () => {
    logApiError(`/v1/staffing/projects/${PID}/plan/positions/missing`, 404, 'Not Found');
    expect(getErrorLog().length).toBeGreaterThanOrEqual(1);
  });
});
