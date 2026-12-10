const basePath = process.env.NEXT_PUBLIC_IC_BASE_PATH || '';

export function appUrl(path) {
  if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//')) return path;
  if (!basePath || path === basePath || path.startsWith(basePath + '/')) return path;
  return path === '/' ? basePath : basePath + path;
}
