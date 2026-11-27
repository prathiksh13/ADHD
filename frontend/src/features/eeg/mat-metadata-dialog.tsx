export interface MatVariableInfo {
  name: string;
  shape: [number, number];
  dtype: string;
}

export interface MatInspectResponse {
  variables: MatVariableInfo[];
  detected: {
    data_variable: string | null;
    labels: string[] | null;
    sfreq: number | null;
    units: string | null;
    condition: string | null;
    reference: string | null;
  };
  missing: string[];
}
