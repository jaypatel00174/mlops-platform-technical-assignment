import { TestRequest } from '@angular/common/http/testing';

import { Deployment, Model, Version } from '../app/api/types';
import { Role } from '../app/core/auth.service';

/** Put a signed-in session in storage, so AuthService starts as that person. */
export function signInAs(subject: string, roles: Role[]): void {
  const encode = (value: unknown) => btoa(JSON.stringify(value)).replace(/=/g, '');
  const token = `${encode({ alg: 'HS256' })}.${encode({
    sub: subject,
    roles,
    exp: Math.floor(Date.now() / 1000) + 3600,
  })}.sig`;
  sessionStorage.setItem('mlops.session', token);
}

export function signOutForTest(): void {
  sessionStorage.clear();
}

/** The platform's error envelope, as the API sends it. */
export function problem(status: number, code: string, detail: string, correlationId = 'corr-1234') {
  return {
    body: {
      type: 'x',
      title: code,
      status,
      code,
      detail,
      details: {},
      correlation_id: correlationId,
    },
    opts: { status, statusText: code },
  };
}

export function failWith(request: TestRequest, status: number, code: string, detail: string) {
  const { body, opts } = problem(status, code, detail);
  request.flush(body, opts);
}

const NOW = '2026-01-15T12:00:00Z';

export function model(overrides: Partial<Model> = {}): Model {
  return {
    id: 'pump-failure-predictor',
    name: 'Pump Failure Predictor',
    owner: 'Reliability AI Team',
    framework: 'scikit-learn',
    tags: [],
    version_count: 2,
    latest_version: '2.0.0',
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  };
}

export function version(overrides: Partial<Version> = {}): Version {
  return {
    id: 'pump-failure-predictor@1.0.0',
    model_id: 'pump-failure-predictor',
    version: '1.0.0',
    algorithm: 'gradient-boosting',
    artifact_uri: 's3://models/pump/1.0.0',
    artifact_digest: `sha256:${'a'.repeat(64)}`,
    training_data_ref: 's3://datasets/pump',
    registered_by: 'alice',
    stage: 'DRAFT',
    approval_status: 'PENDING',
    runtime_type: 'generic',
    metadata: {},
    tags: [],
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  };
}

export function deployment(overrides: Partial<Deployment> = {}): Deployment {
  return {
    deployment_id: 'dep-1',
    model_id: 'pump-failure-predictor',
    version: '2.0.0',
    environment: 'staging',
    type: 'DEPLOY',
    status: 'SUCCEEDED',
    attempt: 1,
    failure_class: null,
    error: null,
    requested_by: 'alice',
    rollback_of: null,
    correlation_id: 'corr-dep-1',
    created_at: NOW,
    updated_at: NOW,
    ...overrides,
  };
}
