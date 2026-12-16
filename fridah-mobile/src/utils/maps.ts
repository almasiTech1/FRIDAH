import { Alert, Linking } from 'react-native'

export interface Place {
  lat?: number | string | null
  lng?: number | string | null
  address?: string
}

/** A valid coordinate pair as "lat,lng", or null (rejects blanks, text and impossible values). */
const coordinates = (p: Place): string | null => {
  if (p.lat == null || p.lng == null || p.lat === '' || p.lng === '') return null
  const lat = Number(p.lat)
  const lng = Number(p.lng)
  if (!Number.isFinite(lat) || !Number.isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null
  return `${lat},${lng}`
}

/**
 * Google Maps directions link. Uses the exact pin when there is one, otherwise the address, and needs no API key:
 * on a phone it opens the Google Maps app (or the browser) with turn-by-turn directions from where the person is.
 */
export const directionsUrl = (p: Place): string | null => {
  const where = coordinates(p) ?? (p.address?.trim() ? encodeURIComponent(p.address.trim()) : null)
  return where ? `https://www.google.com/maps/dir/?api=1&destination=${where}` : null
}

export const openDirections = async (p: Place) => {
  const url = directionsUrl(p)
  if (!url) return
  try {
    await Linking.openURL(url)
  } catch {
    Alert.alert('Could not open maps', 'Please check that a maps app or browser is installed.')
  }
}
