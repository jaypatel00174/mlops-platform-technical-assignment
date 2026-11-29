import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { deployment, failWith, signInAs, signOutForTest } from '../../../testing/fixtures';
import { Deployments } from './deployments';

function setup() {
  signInAs('root', ['admin']);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const backend = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(Deployments);
  fixture.detectChanges();
  return { backend, fixture, page: fixture.nativeElement as HTMLElement };
}

const rows = (page: HTMLElement) => page.querySelectorAll('tbody tr.clickable').length;
const click = (page: HTMLElement, label: string) =>
  (
    [...page.querySelectorAll('.segmented button')].find((b) =>
      b.textContent?.trim().startsWith(label),
    ) as HTMLButtonElement
  ).click();

const THREE = [
  deployment({ deployment_id: 'a', status: 'SUCCEEDED', environment: 'staging' }),
  deployment({
    deployment_id: 'b',
    status: 'FAILED',
    environment: 'production',
    model_id: 'valve',
  }),
  deployment({ deployment_id: 'c', status: 'DEPLOYING', environment: 'staging' }),
];

describe('Deployments page', () => {
  afterEach(() => signOutForTest());

  it('shows skeletons first, then a row per deployment with counts per status', async () => {
    const { backend, fixture, page } = setup();
    expect(page.querySelectorAll('.skeleton').length).toBeGreaterThan(0);

    backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: THREE });
    fixture.detectChanges();
    await fixture.whenStable();

    expect(rows(page)).toBe(3);
    const counts = [...page.querySelectorAll('.segmented')[0]!.querySelectorAll('.count')].map(
      (c) => c.textContent?.trim(),
    );
    expect(counts).toEqual(['3', '1', '1', '1', '0']); // all, in flight, succeeded, failed, rolled back
    expect(page.querySelector('.livepill')).not.toBeNull(); // something is moving
  });

  it('filters by status, by environment and by text', async () => {
    const { backend, fixture, page } = setup();
    backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: THREE });
    fixture.detectChanges();
    await fixture.whenStable();

    click(page, 'Failed');
    fixture.detectChanges();
    expect(rows(page)).toBe(1);

    click(page, 'All');
    click(page, 'staging');
    fixture.detectChanges();
    expect(rows(page)).toBe(2);

    click(page, 'All environments');
    const input = page.querySelector('input[type="search"]') as HTMLInputElement;
    input.value = 'valve';
    input.dispatchEvent(new Event('input'));
    fixture.detectChanges();
    expect(rows(page)).toBe(1);
  });

  it('offers to clear filters when nothing matches', async () => {
    const { backend, fixture, page } = setup();
    backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: THREE });
    fixture.detectChanges();
    await fixture.whenStable();

    click(page, 'Rolled back');
    fixture.detectChanges();

    expect(page.textContent).toContain('Nothing matches these filters');
    (page.querySelector('app-empty button') as HTMLButtonElement).click();
    fixture.detectChanges();
    expect(rows(page)).toBe(3);
  });

  it('explains an empty system and points to where deployments come from', async () => {
    const { backend, fixture, page } = setup();

    backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: [] });
    fixture.detectChanges();
    await fixture.whenStable();

    expect(page.textContent).toContain('No deployments yet');
    expect(page.textContent).toContain('Deploy an approved version');
  });

  it('shows the error with its reference and a retry when the list cannot load', async () => {
    const { backend, fixture, page } = setup();

    failWith(
      backend.expectOne((r) => r.url === '/api/v1/deployments'),
      500,
      'INTERNAL',
      'it broke',
    );
    fixture.detectChanges();
    await fixture.whenStable();

    expect(page.querySelector('[role="alert"]')?.textContent).toContain('it broke');
    expect(page.querySelector('[role="alert"]')?.textContent).toContain('corr-1234');

    (page.querySelector('[role="alert"] button') as HTMLButtonElement).click();
    backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: THREE });
    fixture.detectChanges();
    await fixture.whenStable();
    expect(rows(page)).toBe(3);
  });
});
