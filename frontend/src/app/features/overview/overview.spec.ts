import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { deployment, failWith, model, signInAs, signOutForTest } from '../../../testing/fixtures';
import { Overview } from './overview';

const EMPTY_BINDINGS = { environment: 'x', items: [] };

function setup() {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), provideHttpClient(), provideHttpClientTesting()],
  });
  const backend = TestBed.inject(HttpTestingController);
  const fixture = TestBed.createComponent(Overview);
  fixture.detectChanges();
  return { backend, fixture, page: fixture.nativeElement as HTMLElement };
}

function answerEverything(
  backend: HttpTestingController,
  data: { models: object[]; deployments: object[] },
) {
  backend
    .expectOne((r) => r.url === '/api/v1/models')
    .flush({ items: data.models, next_cursor: null });
  backend.expectOne((r) => r.url === '/api/v1/deployments').flush({ items: data.deployments });
  for (const env of ['dev', 'staging', 'production']) {
    backend.expectOne(`/api/v1/environments/${env}/bindings`).flush(EMPTY_BINDINGS);
  }
}

describe('Overview', () => {
  beforeEach(() => signInAs('root', ['admin']));
  afterEach(() => signOutForTest());

  it('shows skeletons while loading, then the numbers', async () => {
    const { backend, fixture, page } = setup();
    expect(page.querySelectorAll('.skeleton').length).toBeGreaterThan(0);

    answerEverything(backend, {
      models: [model(), model({ id: 'valve-health-model', name: 'Valve Health Model' })],
      deployments: [
        deployment({ deployment_id: 'a', status: 'DEPLOYING' }),
        deployment({ deployment_id: 'b', status: 'FAILED', failure_class: 'TRANSIENT' }),
        deployment({ deployment_id: 'c', status: 'SUCCEEDED' }),
      ],
    });
    await fixture.whenStable();

    const values = [...page.querySelectorAll('.kpi-value')].map((e) => e.textContent?.trim());
    expect(values).toEqual(['2', '0', '1', '1']); // models, live in production, in flight, failed
    expect(page.querySelector('.skeleton')).toBeNull();
  });

  it('says what to do when nothing is registered yet', async () => {
    const { backend, fixture, page } = setup();

    answerEverything(backend, { models: [], deployments: [] });
    await fixture.whenStable();

    expect(page.textContent).toContain('No models yet');
    expect(page.textContent).toContain('No deployments yet');
  });

  it('explains a server failure, quotes the reference, and recovers on retry', async () => {
    const { backend, fixture, page } = setup();

    // The page asks for five things at once and gives up when the first fails; the rest are cancelled.
    const [first] = backend.match(() => true);
    failWith(first!, 503, 'RUNTIME_UNAVAILABLE', 'the service is overloaded');
    await fixture.whenStable();

    const alert = page.querySelector('[role="alert"]');
    expect(alert?.textContent).toContain('the service is overloaded');
    expect(alert?.textContent).toContain('corr-1234');

    (alert?.querySelector('button') as HTMLButtonElement).click();
    answerEverything(backend, { models: [model()], deployments: [] });
    await fixture.whenStable();

    expect(page.querySelector('[role="alert"]')).toBeNull();
    expect(page.querySelector('.kpi-value')?.textContent?.trim()).toBe('1');
  });

  it('explains an unreachable server in plain words', async () => {
    const { backend, fixture, page } = setup();

    const [first] = backend.match(() => true);
    first!.error(new ProgressEvent('error'), { status: 0 });
    await fixture.whenStable();

    expect(page.querySelector('[role="alert"]')?.textContent).toContain('Cannot reach the server');
  });
});
