import axios, { AxiosError } from 'axios'
import AsyncStorage from '@react-native-async-storage/async-storage'

jest.mock('@/api/services', () => ({
  authApi: { me: jest.fn(), login: jest.fn(), logout: jest.fn(), register: jest.fn() },
  agencyApi: { list: jest.fn().mockResolvedValue({ data: { data: [] } }) },
}))

import api, { setTokens, getAccessToken, getRefreshToken, onSessionExpired } from '@/api/client'
import { authApi } from '@/api/services'
import { useAuthStore } from '@/stores/authStore'

const reject = (config: any, status: number) =>
  Promise.reject(new AxiosError('failed', 'ERR_BAD_REQUEST', config, null, { status, statusText: '', data: {}, headers: {}, config } as any))
const ok = (config: any, data: any = { success: true, data: {} }) => Promise.resolve({ data, status: 200, statusText: 'OK', headers: {}, config })

/** The API accepts only "new-access"; everything else is an expired token. */
function serverWithValidToken() {
  const seen: string[] = []
  api.defaults.adapter = (config: any) => {
    seen.push(String(config.headers.Authorization))
    return config.headers.Authorization === 'Bearer new-access' ? ok(config) : reject(config, 401)
  }
  return seen
}

beforeEach(async () => {
  await AsyncStorage.clear()
  await setTokens('old-access', 'refresh-1')
  jest.restoreAllMocks()
  onSessionExpired(null)
})

describe('expired access token', () => {
  it('refreshes quietly and retries the request', async () => {
    serverWithValidToken()
    jest.spyOn(axios, 'post').mockResolvedValue({ data: { access: 'new-access' } })
    const res = await api.get('/properties/')
    expect(res.status).toBe(200)
    expect(await getAccessToken()).toBe('new-access')
    expect(await getRefreshToken()).toBe('refresh-1')          // refresh token kept when the server does not rotate it
  })

  it('several requests at once share one refresh and all succeed', async () => {
    serverWithValidToken()
    const post = jest.spyOn(axios, 'post').mockResolvedValue({ data: { access: 'new-access' } })
    const all = await Promise.all([api.get('/a/'), api.get('/b/'), api.get('/c/')])
    expect(all.every(r => r.status === 200)).toBe(true)
    expect(post).toHaveBeenCalledTimes(1)
  })
})

describe('session really over (refresh refused)', () => {
  it('fails every waiting request instead of hanging, clears the login and tells the app once', async () => {
    serverWithValidToken()
    jest.spyOn(axios, 'post').mockRejectedValue(new AxiosError('no', 'ERR_BAD_REQUEST', undefined, null, { status: 401 } as any))
    const expired = jest.fn()
    onSessionExpired(expired)
    const results = await Promise.allSettled([api.get('/a/'), api.get('/b/'), api.get('/c/')])
    expect(results.map(r => r.status)).toEqual(['rejected', 'rejected', 'rejected'])      // none left hanging
    expect(await getAccessToken()).toBeNull()
    expect(await getRefreshToken()).toBeNull()
    expect(expired).toHaveBeenCalledTimes(1)
  })

  it('the signed-in screens are dropped: the store forgets the user', async () => {
    // Fresh copies of the API client and store, exactly as the app loads them (the store registers itself).
    let client: typeof import('@/api/client')
    let store: typeof import('@/stores/authStore')
    let freshAxios: any
    jest.isolateModules(() => {
      freshAxios = require('axios')
      freshAxios = freshAxios.default ?? freshAxios
      client = require('@/api/client')
      store = require('@/stores/authStore')
    })
    await client!.setTokens('old-access', 'refresh-1')
    client!.default.defaults.adapter = (config: any) => reject(config, 401)
    store!.useAuthStore.setState({ user: { id: 'u1', role: 'tenant' } as any, agencies: [] })
    jest.spyOn(freshAxios, 'post').mockRejectedValue(new AxiosError('no', 'ERR_BAD_REQUEST', undefined, null, { status: 401 } as any))
    await client!.default.get('/properties/').catch(() => {})
    expect(store!.useAuthStore.getState().user).toBeNull()
  })
})

describe('no signal is not a logout', () => {
  it('keeps the login when the refresh call cannot reach the server', async () => {
    serverWithValidToken()
    jest.spyOn(axios, 'post').mockRejectedValue(new AxiosError('Network Error', 'ERR_NETWORK'))
    const expired = jest.fn()
    onSessionExpired(expired)
    await expect(api.get('/properties/')).rejects.toBeTruthy()
    expect(await getRefreshToken()).toBe('refresh-1')
    expect(expired).not.toHaveBeenCalled()
  })
})

describe('anonymous calls', () => {
  it('a 401 with no login (like a wrong password) never triggers a refresh or a logout', async () => {
    await AsyncStorage.clear()
    api.defaults.adapter = (config: any) => reject(config, 401)
    const post = jest.spyOn(axios, 'post')
    const expired = jest.fn()
    onSessionExpired(expired)
    await expect(api.post('/auth/login/', {})).rejects.toBeTruthy()
    expect(post).not.toHaveBeenCalled()
    expect(expired).not.toHaveBeenCalled()
  })
})

describe('opening the app', () => {
  const profile = { id: 'u1', role: 'tenant', first_name: 'Amina' }
  beforeEach(() => useAuthStore.setState({ user: null, agencies: [], initialized: false }))

  it('works offline: opens with the saved profile instead of logging the person out', async () => {
    await AsyncStorage.setItem('fridah_user', JSON.stringify(profile))
    ;(authApi.me as jest.Mock).mockRejectedValue(new AxiosError('Network Error', 'ERR_NETWORK'))
    await useAuthStore.getState().fetchMe()
    expect(useAuthStore.getState().user).toEqual(profile)
    expect(await getAccessToken()).toBe('old-access')
  })

  it('logs out only when the server rejects the login', async () => {
    await AsyncStorage.setItem('fridah_user', JSON.stringify(profile))
    ;(authApi.me as jest.Mock).mockRejectedValue(new AxiosError('x', 'ERR_BAD_REQUEST', undefined, null, { status: 401 } as any))
    await useAuthStore.getState().fetchMe()
    expect(useAuthStore.getState().user).toBeNull()
    expect(await getAccessToken()).toBeNull()
    expect(await AsyncStorage.getItem('fridah_user')).toBeNull()
  })

  it('offline with no saved profile shows Login but keeps the tokens for next time', async () => {
    ;(authApi.me as jest.Mock).mockRejectedValue(new AxiosError('Network Error', 'ERR_NETWORK'))
    await useAuthStore.getState().fetchMe()
    expect(useAuthStore.getState().user).toBeNull()
    expect(await getAccessToken()).toBe('old-access')
  })
})
