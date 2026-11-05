export interface ForecastRecord {
  date: string;
  upper?: number | null;
  lower?: number | null;
  [key: string]: number | null | string | undefined;
}

export interface ComponentRecord {
  date: string;
  pred_seasonal?: number | null;
  pred_trend?: number | null;
  pred_residual?: number | null;
  [key: string]: number | null | string | undefined;
}

export interface AgencyRecord {
  date: string;
  IHS?: number | null;
  LMCA?: number | null;
  HMG?: number | null;
  [key: string]: number | null | string | undefined;
}

export interface FactorRecord {
  date: string;
  [country: string]: number | null | string;
}

export interface FactorGroup {
  name: string;
  data: FactorRecord[];
}

export interface GradCAMRecord {
  date: string;
  [group: string]: number | null | string;
}

export interface GradCAMData {
  trend_groups?:    string[];
  seasonal_groups?: string[];
  trend_gradcam?:   GradCAMRecord[];
  seasonal_gradcam?: GradCAMRecord[];
}

export interface ForecastData {
  target: string;
  output_date: string;
  rows: number;
  columns: string[];
  data: ForecastRecord[];
  seasonal?: ComponentRecord[];
  trend?: ComponentRecord[];
  residual?: ComponentRecord[];
  agency?: AgencyRecord[];
  factors?: FactorGroup[];
  gradcam?: GradCAMData;
}
