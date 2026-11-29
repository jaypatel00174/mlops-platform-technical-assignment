import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Version } from '../../api/types';
import { Role } from '../../core/auth.service';
import { model, signInAs, signOutForTest, version } from '../../../testing/fixtures';
import { VersionsTab } from './versions-tab';

function render(roles: Role[], versions: Version[]) {
  signInAs('someone', roles);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const fixture = TestBed.createComponent(VersionsTab);
  fixture.componentRef.setInput('model', model());
  fixture.componentRef.setInput('versions', versions);
  fixture.detectChanges();
  return { fixture, page: fixture.nativeElement as HTMLElement };
}

const rowFor = (page: HTMLElement, name: string) =>
  [...page.querySelectorAll('tbody tr.clickable')].find((r) =>
    r.textContent?.includes(`v${name}`),
  )!;
const hasActions = (page: HTMLElement, name: string) =>
  rowFor(page, name).querySelector('button[aria-label^="Actions for"]') !== null;

const DRAFT = version({ version: '1.0.0', stage: 'DRAFT', approval_status: 'PENDING' });
const VALIDATED = version({ version: '2.0.0', stage: 'VALIDATED', approval_status: 'PENDING' });
const APPROVED = version({ version: '3.0.0', stage: 'APPROVED', approval_status: 'APPROVED' });
const REJECTED = version({ version: '4.0.0', stage: 'VALIDATED', approval_status: 'REJECTED' });
const ARCHIVED = version({ version: '5.0.0', stage: 'ARCHIVED', approval_status: 'APPROVED' });
const ALL = [DRAFT, VALIDATED, APPROVED, REJECTED, ARCHIVED];

describe('VersionsTab', () => {
  afterEach(() => signOutForTest());

  it('lists versions newest first, in semantic order', () => {
    const { page } = render(
      ['viewer'],
      [version({ version: '1.2.0' }), version({ version: '1.10.0' })],
    );

    const order = [...page.querySelectorAll('tbody tr.clickable strong')].map((e) =>
      e.textContent?.trim(),
    );
    expect(order).toEqual(['v1.10.0', 'v1.2.0']);
  });

  it('offers a viewer no actions at all', () => {
    const { page } = render(['viewer'], ALL);

    for (const v of ALL) expect(hasActions(page, v.version)).toBe(false);
  });

  it('lets an ML engineer validate or deploy, but not approve', () => {
    const { page } = render(['ml-engineer'], ALL);

    expect(hasActions(page, '1.0.0')).toBe(true); // validate and deploy a draft
    expect(hasActions(page, '3.0.0')).toBe(true); // deploy
    expect(hasActions(page, '4.0.0')).toBe(false); // rejected: nothing can be done
    expect(hasActions(page, '5.0.0')).toBe(false); // archived: nothing can be done
  });

  it('lets an approver decide on a validated version only', () => {
    const { page } = render(['approver'], ALL);

    expect(hasActions(page, '2.0.0')).toBe(true);
    expect(hasActions(page, '1.0.0')).toBe(false);
    expect(hasActions(page, '3.0.0')).toBe(false);
  });

  it('lets a release manager deploy and archive', () => {
    const { page } = render(['release-manager'], ALL);

    expect(hasActions(page, '3.0.0')).toBe(true);
    expect(hasActions(page, '5.0.0')).toBe(false);
  });

  it('shows an archived version as archived and a rejected one as rejected', () => {
    const { page } = render(['admin'], ALL);

    expect(rowFor(page, '5.0.0').textContent).toContain('Archived');
    expect(rowFor(page, '4.0.0').textContent).toContain('Rejected');
  });

  it('shows where a version is live and how it is doing', async () => {
    signInAs('someone', ['viewer']);
    TestBed.configureTestingModule({
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    const fixture = TestBed.createComponent(VersionsTab);
    fixture.componentRef.setInput('model', model());
    fixture.componentRef.setInput('versions', [version({ version: '2.0.0' })]);
    fixture.componentRef.setInput('status', {
      model_id: 'pump-failure-predictor',
      status: 'DEGRADED',
      evaluated_at: '2026-01-15T12:00:00Z',
      items: [
        {
          version: '2.0.0',
          environment: 'production',
          live: true,
          status: 'DEGRADED',
          reasons: [],
          last_sample_at: null,
          window_means: {},
        },
      ],
    });
    fixture.detectChanges();
    await fixture.whenStable();

    const row = (fixture.nativeElement as HTMLElement).querySelector('tbody tr.clickable')!;
    expect(row.querySelector('.env-pill')?.textContent?.trim()).toBe('production');
    expect(row.textContent).toContain('Degraded');
  });

  it('invites registering the first version when there are none', () => {
    const { page } = render(['ml-engineer'], []);

    expect(page.textContent).toContain('No versions yet');
    expect(page.textContent).toContain('Register the first version');
  });

  it('expands a row to show the artifact and its digest', async () => {
    const { fixture, page } = render(['viewer'], [version({ version: '1.0.0' })]);

    (rowFor(page, '1.0.0') as HTMLElement).click();
    fixture.detectChanges();
    await fixture.whenStable();

    expect(page.textContent).toContain('s3://models/pump/1.0.0');
    expect(page.textContent).toContain(`sha256:${'a'.repeat(64)}`);
  });
});
