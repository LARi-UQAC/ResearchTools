/** Data exchanged with the service, and the shapes that the page draws. */
export type Config = {
  grid: { cols: number; rows: number; cell_size: number };
  obstacle: { center_cols: number; center_rows: number };
  time: { default_final_s: number; clock_resolution_s: number };
  colors: Record<'path' | 'trail' | 'obstacle' | 'robot' | 'grid' | 'text' | 'r_dot' | 'angle_dot' | 'speed', string>;
  view: { margin_px: number; range_margin: number };
};
export type Sample = { t: number; x: number; y: number; r: number; angle: number; r_dot: number; angle_dot: number; speed: number; segment: number };
export type Trajectory = { final_time_s: number; waypoints: [number, number][]; collisions: number[]; samples?: Sample[]; sample_count?: number };
export type RunState = { state: 'idle' | 'ready' | 'running' | 'stopped' | 'finished'; t: number; final_time_s: number; sample_count: number; samples_sent: number; viewers: number; record_error: string };
export type Point = [number, number];
export type Shape = { kind: 'line' | 'polyline' | 'polygon' | 'rect' | 'text'; role: string; color: string; points: Point[]; text?: string; filled?: boolean };
