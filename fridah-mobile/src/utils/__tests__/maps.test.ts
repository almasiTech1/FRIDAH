import { Alert, Linking } from 'react-native'
import { directionsUrl, openDirections } from '@/utils/maps'

describe('directions link', () => {
  it('uses the exact pin when there is one (numbers or text from the API)', () => {
    expect(directionsUrl({ lat: -1.292066, lng: 36.821946 })).toBe('https://www.google.com/maps/dir/?api=1&destination=-1.292066,36.821946')
    expect(directionsUrl({ lat: '-1.292066', lng: '36.821946', address: 'ignored' })).toContain('destination=-1.292066,36.821946')
  })
  it('falls back to the address when the pin is missing or impossible', () => {
    expect(directionsUrl({ lat: null, lng: null, address: 'Lavington, Nairobi' })).toBe('https://www.google.com/maps/dir/?api=1&destination=Lavington%2C%20Nairobi')
    expect(directionsUrl({ lat: 500, lng: 36.8, address: 'Karen' })).toContain('destination=Karen')
    expect(directionsUrl({ lat: 'north', lng: '36', address: 'Karen' })).toContain('destination=Karen')
  })
  it('gives nothing when there is nowhere to go', () => {
    expect(directionsUrl({})).toBeNull()
    expect(directionsUrl({ address: '   ' })).toBeNull()
  })
})

describe('opening maps', () => {
  afterEach(() => jest.restoreAllMocks())
  it('opens the link', async () => {
    const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(true as never)
    await openDirections({ address: 'Westlands' })
    expect(open).toHaveBeenCalledWith('https://www.google.com/maps/dir/?api=1&destination=Westlands')
  })
  it('tells the person if nothing can open it, instead of failing silently', async () => {
    jest.spyOn(Linking, 'openURL').mockRejectedValue(new Error('no handler'))
    const alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {})
    await openDirections({ address: 'Westlands' })
    expect(alert).toHaveBeenCalled()
  })
  it('does nothing without a destination', async () => {
    const open = jest.spyOn(Linking, 'openURL')
    open.mockClear()                                   // React Native's own mock keeps calls from earlier tests
    await openDirections({})
    expect(open).not.toHaveBeenCalled()
  })
})
