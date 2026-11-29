import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { Role } from '../../core/auth.service';
import { deployment, failWith, signInAs, signOutForTest } from '../../../testing/fixtures';
import { DeploymentDetail } from './deployment-detail';

function open(roles: Role[], overrides: Parameters<typeof deployment>[0]) {
  signInAs('someone', roles);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const backend = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(DeploymentDetail);
  fixture.componentRef.setInput('id', 'dep-1');
  fixture.detectChanges();
  backend.expectOne('/api/v1/deployments/dep-1/events').flush({
    deployment: deployment(overrides),
    attempts: [
      {
        attempt_no: 1,
        outcome: 'FAILED',
        started_at: '2026-01-15T12:00:00Z',
        finished_at: '2026-01-15T12:00:05Z',
        error: 'RuntimeTimeout: no answer',
        runtime_ref: null,
      },
    ],
    events: [
      {
        occurred_at: '2026-01-15T12:00:00Z',
        actor: 'alice',
        action: 'deployment.requested',
        details: null,
      },
    ],
  });
  return { backend, fixture, page: fixture.nativeElement as HTMLElement };
}

const buttons = (page: HTMLElement) =>
  [...page.querySelectorAll('.actions button')].map((b) => b.textContent?.trim());

describe('DeploymentDetail', () => {
  afterEach(() => signOutForTest());

  it('explains a failure in words and names its class', async () => {
    const { fixture, page } = open(['ml-engineer'], {
      status: 'FAILED',
      failure_class: 'PERMANENT_RUNTIME',
      error: 'RuntimeRejected: the runtime refuses this model',
    });
    await fixture.whenStable();

    const box = page.querySelector('.failure');
    expect(box?.textContent).toContain('The runtime refused this model');
    expect(box?.textContent).toContain('PERMANENT_RUNTIME');
    expect(box?.textContent).toContain('the runtime refuses this model');
  });

  it('lists the attempts and what happened', async () => {
    const { fixture, page } = open(['viewer'], { status: 'FAILED', failure_class: 'TRANSIENT' });
    await fixture.whenStable();

    expect(page.querySelector('.attempts')?.textContent).toContain('RuntimeTimeout: no answer');
    expect(page.querySelector('.timeline')?.textContent).toContain('Deployment requested');
  });

  it('offers Retry to someone who may deploy there, for a failed deployment', async () => {
    const { fixture, page } = open(['ml-engineer'], { status: 'FAILED', environment: 'staging' });
    await fixture.whenStable();

    expect(buttons(page)).toEqual(['Retry']);
  });

  it('does not offer Retry to a viewer or to an ML engineer for production', async () => {
    const viewer = open(['viewer'], { status: 'FAILED' });
    await viewer.fixture.whenStable();
    expect(buttons(viewer.page)).toEqual([]);

    TestBed.resetTestingModule();
    const engineer = open(['ml-engineer'], { status: 'FAILED', environment: 'production' });
    await engineer.fixture.whenStable();
    expect(buttons(engineer.page)).toEqual([]);
  });

  it('offers Roll back for a successful deployment to a release manager', async () => {
    const { fixture, page } = open(['release-manager'], {
      status: 'SUCCEEDED',
      environment: 'production',
    });
    await fixture.whenStable();

    expect(buttons(page)).toEqual(['Roll back']);
  });

  it('asks the API to retry when Retry is pressed', async () => {
    const { backend, fixture, page } = open(['ml-engineer'], { status: 'FAILED' });
    await fixture.whenStable();

    (page.querySelector('.actions button') as HTMLButtonElement).click();

    const request = backend.expectOne('/api/v1/deployments/dep-1/retry');
    expect(request.request.method).toBe('POST');
  });

  it('shows the progress as a stepper that ends in failure', async () => {
    const { fixture, page } = open(['viewer'], { status: 'FAILED' });
    await fixture.whenStable();

    const states = [...page.querySelectorAll('.steps li')].map((li) => li.className);
    expect(states).toEqual(['done', 'done', 'done', 'failed']);
  });

  it('shows an error panel with a way back when the timeline cannot be loaded', async () => {
    signInAs('someone', ['viewer']);
    TestBed.configureTestingModule({
      providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
    });
    const backend = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(DeploymentDetail);
    fixture.componentRef.setInput('id', 'dep-missing');
    fixture.detectChanges();

    failWith(
      backend.expectOne('/api/v1/deployments/dep-missing/events'),
      404,
      'NOT_FOUND',
      'deployment does not exist',
    );
    await fixture.whenStable();

    const text = (fixture.nativeElement as HTMLElement).textContent;
    expect(text).toContain('deployment does not exist');
    expect(text).toContain('corr-1234');
  });
});
