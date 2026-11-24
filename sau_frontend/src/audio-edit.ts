export interface AudioEdit {
  audio_id: number;
  mode: "mix" | "replace";
  original_volume: number;
  music_volume: number;
  start: number;
  loop: boolean;
  fade_in: number;
  fade_out: number;
}
export interface AudioAsset {
  id: number;
  name: string;
  artist: string;
  source: string;
  duration: number;
  size: number;
  is_preview: number;
}
export const musicDefaults = (audio_id: number): AudioEdit => ({
  audio_id,
  mode: "mix",
  original_volume: 100,
  music_volume: 20,
  start: 0,
  loop: true,
  fade_in: 1,
  fade_out: 1,
});
