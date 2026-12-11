export function uploadProblem(file: { name: string; size: number }, maxBytes: number): string | null {
  if (file.size > maxBytes) return `File exceeds the ${(maxBytes / 1048576).toFixed(0)} MiB limit.`;
  if (!/\.(pdf|docx|txt)$/i.test(file.name)) return 'Only PDF, DOCX and TXT documents are supported.';
  return null;
}
