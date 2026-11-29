import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';

import { ModelStatus } from '../../api/types';
import { version } from '../../../testing/fixtures';
import { MonitoringTab } from './monitoring-tab';

/** The tab's selection is internal state; tests read it the way the template does. */
interface Selection {
  version(): string | null;
  environment(): string | null;
  pickVersion(version: string): void;
}

function status(items: Partial<ModelStatus['items'][number]>[]): ModelStatus {
  return {
    model_id: 'pump-failure-predictor',
    status: 'HEALTHY',
    evaluated_at: '2026-01-15T12:00:00Z',
    items: items.map((item) => ({
      version: '1.0.0',
      environment: 'production',
      live: false,
      status: 'HEALTHY',
      reasons: [],
      last_sample_at: null,
      window_means: {},
      ...item,
    })),
  };
}

function open() {
  TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  const fixture = TestBed.createComponent(MonitoringTab);
  fixture.componentRef.setInput('modelId', 'pump-failure-predictor');
  fixture.componentRef.setInput('versions', [
    version({ version: '1.0.0' }),
    version({ version: '2.0.0' }),
    version({ version: '3.0.0' }),
  ]);
  fixture.detectChanges();
  return { fixture, tab: fixture.componentInstance as unknown as Selection };
}

describe('MonitoringTab default selection', () => {
  it('starts on the newest version when nothing is known about health', () => {
    const { tab } = open();

    expect(tab.version()).toBe('3.0.0');
  });

  it('moves to the version that is live in production once health arrives', async () => {
    const { fixture, tab } = open();
    expect(tab.version()).toBe('3.0.0');

    fixture.componentRef.setInput(
      'status',
      status([
        { version: '2.0.0', environment: 'production', live: true },
        { version: '2.0.0', environment: 'staging', live: true },
      ]),
    );
    fixture.detectChanges();
    await fixture.whenStable();

    expect(tab.version()).toBe('2.0.0');
    expect(tab.environment()).toBe('production');
  });

  it('prefers a live version over one that merely has data', async () => {
    const { fixture, tab } = open();

    fixture.componentRef.setInput(
      'status',
      status([
        { version: '1.0.0', environment: 'production', last_sample_at: '2026-01-15T11:00:00Z' },
        { version: '2.0.0', environment: 'staging', live: true },
      ]),
    );
    fixture.detectChanges();
    await fixture.whenStable();

    expect([tab.version(), tab.environment()]).toEqual(['2.0.0', 'staging']);
  });

  it('never overrides a version the person chose', async () => {
    const { fixture, tab } = open();
    tab.pickVersion('1.0.0');

    fixture.componentRef.setInput(
      'status',
      status([{ version: '2.0.0', environment: 'production', live: true }]),
    );
    fixture.detectChanges();
    await fixture.whenStable();

    expect(tab.version()).toBe('1.0.0');
  });
});
