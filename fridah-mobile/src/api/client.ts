import axios, {
  AxiosInstance,
  InternalAxiosRequestConfig,
  AxiosResponse,
} from 'axios'
import AsyncStorage from '@react-native-async-storage/async-storage'

// React Native doesn't provide Node's `process.env` types/runtime by default;
// Metro can inline process.env.X via babel-plugin-transform-inline-environment-variables
// if configured, but referencing it untyped broke under stricter TS. Fall back safely.
declare const process: { env?: Record<string, string | undefined> } | undefined
const BASE_URL =
  (typeof process !== 'undefined' && process?.env?.FRIDAH_API_URL) || 'https://api.fridah.co.ke/api/v1'

// ─── Token helpers ──────────────────────────────────────────────────────────
export const getAccessToken = async (): Promise<string | null> =>
  AsyncStorage.getItem('fridah_access')

export const getRefreshToken = async (): Promise<string | null> =>
  AsyncStorage.getItem('fridah_refresh')

export const setTokens = async (access: string, refresh: string) => {
  await AsyncStorage.setMany({
    fridah_access: access,
    fridah_refresh: refresh,
  })
}

export const clearTokens = async () => {
  await AsyncStorage.removeMany(['fridah_access', 'fridah_refresh'])
}

// ─── Axios instance ──────────────────────────────────────────────────────────
const api: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 20000,
  headers: { 'Content-Type': 'application/json' },
})

// Request interceptor — attach access token
api.interceptors.request.use(async (config: InternalAxiosRequestConfig) => {
  const token = await getAccessToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

// Response interceptor — silent refresh on 401
type Waiter = { resolve: (token: string) => void; reject: (error: unknown) => void }
let isRefreshing = false
let waiters: Waiter[] = []

// The auth store registers here so the screens return to Login when the session truly ends
// (refresh token expired or revoked). Without this the app kept showing logged-in screens
// while every request failed.
let sessionExpiredHandler: (() => void) | null = null
export const onSessionExpired = (fn: (() => void) | null) => {
  sessionExpiredHandler = fn
}

const releaseWaiters = (token: string | null, error?: unknown) => {
  const list = waiters
  waiters = []
  list.forEach(w => (token ? w.resolve(token) : w.reject(error)))
}

api.interceptors.response.use(
  (res: AxiosResponse) => {
    // Plain DRF ListAPIViews (no custom envelope) return raw pagination
    // {count, next, previous, results}. Every call site expects the uniform
    // {success, data} envelope used by the rest of the API, so normalize here
    // rather than special-casing dozens of call sites. (Mirrors the same fix
    // applied to the web client.)
    const body = res.data
    if (body && typeof body === 'object' && 'results' in body && !('success' in body)) {
      res.data = { success: true, data: body }
    }
    return res
  },
  async error => {
    const original = error.config
    // Only a rejected *signed-in* request means an expired session. A 401 on an anonymous call
    // (for example a wrong password at login) must not log anyone out.
    const hadToken = !!original?.headers?.Authorization
    if (error.response?.status !== 401 || !original || original._retry || !hadToken) {
      return Promise.reject(error)
    }
    const refreshToken = await getRefreshToken()
    if (!refreshToken) {
      await clearTokens()
      sessionExpiredHandler?.()
      return Promise.reject(error)
    }
    if (isRefreshing) {
      // Another request is already refreshing: wait for its outcome (success OR failure).
      return new Promise((resolve, reject) => {
        waiters.push({
          resolve: token => {
            original._retry = true
            original.headers.Authorization = `Bearer ${token}`
            resolve(api(original))
          },
          reject,
        })
      })
    }
    original._retry = true
    isRefreshing = true
    try {
      const { data } = await axios.post(`${BASE_URL}/auth/refresh/`, {
        refresh: refreshToken,
      })
      const newAccess = data.access
      const newRefresh = data.refresh || refreshToken
      await setTokens(newAccess, newRefresh)
      releaseWaiters(newAccess)
      original.headers.Authorization = `Bearer ${newAccess}`
      return api(original)
    } catch (refreshError: any) {
      releaseWaiters(null, error)                   // never leave queued requests hanging
      const status = refreshError?.response?.status
      if (status === 400 || status === 401 || status === 403) {
        // The refresh token itself was refused: the session is over.
        await clearTokens()
        sessionExpiredHandler?.()
      }
      // No response at all (offline, timeout): keep the tokens so the next try can still work.
      return Promise.reject(error)
    } finally {
      isRefreshing = false
    }
  },
)

export default api
