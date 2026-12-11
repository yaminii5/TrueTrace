/**
 * Curated cascading location dataset: Country -> State/Province -> City.
 * Users can pick from these lists or enter any custom value freely.
 */
export const LOCATION_DATA: Record<string, Record<string, string[]>> = {
  India: {
    "Andhra Pradesh": ["Visakhapatnam", "Vijayawada", "Guntur", "Nellore", "Kurnool", "Tirupati"],
    "Arunachal Pradesh": ["Itanagar", "Naharlagun", "Pasighat", "Tawang"],
    Assam: ["Guwahati", "Silchar", "Dibrugarh", "Jorhat", "Nagaon", "Tezpur"],
    Bihar: ["Patna", "Gaya", "Bhagalpur", "Muzaffarpur", "Darbhanga", "Purnia"],
    Chhattisgarh: ["Raipur", "Bhilai", "Bilaspur", "Korba", "Durg"],
    Delhi: ["New Delhi", "Delhi", "Dwarka", "Rohini", "Saket"],
    Goa: ["Panaji", "Margao", "Vasco da Gama", "Mapusa", "Ponda"],
    Gujarat: ["Ahmedabad", "Surat", "Vadodara", "Rajkot", "Bhavnagar", "Jamnagar", "Gandhinagar"],
    Haryana: ["Gurugram", "Faridabad", "Panipat", "Ambala", "Karnal", "Hisar", "Rohtak"],
    "Himachal Pradesh": ["Shimla", "Dharamshala", "Solan", "Mandi", "Kullu"],
    "Jammu and Kashmir": ["Srinagar", "Jammu", "Anantnag", "Baramulla", "Udhampur"],
    Jharkhand: ["Ranchi", "Jamshedpur", "Dhanbad", "Bokaro", "Hazaribagh"],
    Karnataka: ["Bengaluru", "Mysuru", "Hubballi", "Mangaluru", "Belagavi", "Kalaburagi"],
    Kerala: ["Kochi", "Thiruvananthapuram", "Kozhikode", "Thrissur", "Kollam", "Kannur"],
    Ladakh: ["Leh", "Kargil"],
    "Madhya Pradesh": ["Indore", "Bhopal", "Jabalpur", "Gwalior", "Ujjain", "Sagar"],
    Maharashtra: ["Mumbai", "Pune", "Nagpur", "Thane", "Nashik", "Aurangabad", "Solapur"],
    Manipur: ["Imphal", "Thoubal", "Bishnupur"],
    Meghalaya: ["Shillong", "Tura", "Jowai"],
    Mizoram: ["Aizawl", "Lunglei", "Champhai"],
    Nagaland: ["Kohima", "Dimapur", "Mokokchung"],
    Odisha: ["Bhubaneswar", "Cuttack", "Rourkela", "Sambalpur", "Puri"],
    Puducherry: ["Puducherry", "Karaikal", "Yanam"],
    Punjab: ["Ludhiana", "Amritsar", "Jalandhar", "Patiala", "Bathinda", "Mohali"],
    Rajasthan: ["Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer", "Bikaner"],
    Sikkim: ["Gangtok", "Namchi", "Gyalshing"],
    "Tamil Nadu": ["Chennai", "Coimbatore", "Madurai", "Tiruchirappalli", "Salem", "Tirunelveli"],
    Telangana: ["Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam"],
    Tripura: ["Agartala", "Udaipur", "Dharmanagar"],
    "Uttar Pradesh": ["Lucknow", "Kanpur", "Noida", "Ghaziabad", "Agra", "Varanasi", "Prayagraj"],
    Uttarakhand: ["Dehradun", "Haridwar", "Roorkee", "Haldwani", "Nainital"],
    "West Bengal": ["Kolkata", "Howrah", "Siliguri", "Durgapur", "Asansol"],
    Chandigarh: ["Chandigarh"],
  },
  "United States": {
    California: ["Los Angeles", "San Francisco", "San Diego", "San Jose", "Sacramento"],
    "New York": ["New York City", "Buffalo", "Rochester", "Albany", "Syracuse"],
    Texas: ["Houston", "Austin", "Dallas", "San Antonio", "Fort Worth"],
    Florida: ["Miami", "Orlando", "Tampa", "Jacksonville"],
    Illinois: ["Chicago", "Aurora", "Naperville", "Springfield"],
    Washington: ["Seattle", "Spokane", "Tacoma", "Bellevue"],
    Massachusetts: ["Boston", "Cambridge", "Worcester"],
    "New Jersey": ["Newark", "Jersey City", "Edison", "Princeton"],
  },
  "United Kingdom": {
    England: ["London", "Manchester", "Birmingham", "Leeds", "Liverpool", "Bristol"],
    Scotland: ["Edinburgh", "Glasgow", "Aberdeen", "Dundee"],
    Wales: ["Cardiff", "Swansea", "Newport"],
    "Northern Ireland": ["Belfast", "Derry", "Lisburn"],
  },
  "United Arab Emirates": {
    Dubai: ["Dubai"],
    "Abu Dhabi": ["Abu Dhabi", "Al Ain"],
    Sharjah: ["Sharjah"],
    Ajman: ["Ajman"],
  },
  Singapore: {
    Singapore: ["Singapore", "Jurong", "Tampines", "Woodlands"],
  },
  Canada: {
    Ontario: ["Toronto", "Ottawa", "Mississauga", "Hamilton", "Waterloo"],
    "British Columbia": ["Vancouver", "Victoria", "Surrey", "Burnaby"],
    Quebec: ["Montreal", "Quebec City", "Laval"],
    Alberta: ["Calgary", "Edmonton"],
  },
  Australia: {
    "New South Wales": ["Sydney", "Newcastle", "Wollongong"],
    Victoria: ["Melbourne", "Geelong", "Ballarat"],
    Queensland: ["Brisbane", "Gold Coast", "Cairns"],
    "Western Australia": ["Perth", "Fremantle"],
  },
  Germany: {
    Bavaria: ["Munich", "Nuremberg", "Augsburg"],
    Berlin: ["Berlin"],
    Hamburg: ["Hamburg"],
    Hesse: ["Frankfurt", "Wiesbaden"],
    "North Rhine-Westphalia": ["Cologne", "Düsseldorf", "Dortmund", "Essen"],
  },
  France: {
    "Île-de-France": ["Paris", "Boulogne-Billancourt", "Versailles"],
    "Auvergne-Rhône-Alpes": ["Lyon", "Grenoble"],
    "Provence-Alpes-Côte d'Azur": ["Marseille", "Nice"],
  },
  Japan: {
    Tokyo: ["Tokyo", "Shinjuku", "Shibuya"],
    Osaka: ["Osaka", "Sakai"],
    Kanagawa: ["Yokohama", "Kawasaki"],
    Aichi: ["Nagoya"],
  },
  "Saudi Arabia": {
    Riyadh: ["Riyadh"],
    Makkah: ["Jeddah", "Makkah"],
    "Eastern Province": ["Dammam", "Khobar"],
  },
  Malaysia: {
    "Kuala Lumpur": ["Kuala Lumpur"],
    Selangor: ["Shah Alam", "Petaling Jaya", "Subang Jaya"],
    Penang: ["George Town", "Butterworth"],
    Johor: ["Johor Bahru"],
  },
  Bangladesh: {
    Dhaka: ["Dhaka", "Gazipur", "Narayanganj"],
    Chattogram: ["Chattogram", "Cox's Bazar"],
    Sylhet: ["Sylhet"],
  },
  "Sri Lanka": {
    Western: ["Colombo", "Negombo", "Dehiwala"],
    Central: ["Kandy"],
    Southern: ["Galle"],
  },
  Nepal: {
    Bagmati: ["Kathmandu", "Lalitpur", "Bhaktapur"],
    Gandaki: ["Pokhara"],
    Koshi: ["Biratnagar"],
  },
};

export const COUNTRIES: string[] = Object.keys(LOCATION_DATA);

function findMatchingKey(record: Record<string, unknown>, value: string): string | undefined {
  const normalized = value.trim().toLowerCase();
  if (!normalized) return undefined;
  return Object.keys(record).find((k) => k.toLowerCase() === normalized);
}

export function getStatesForCountry(country: string): string[] {
  const countryKey = findMatchingKey(LOCATION_DATA, country);
  if (!countryKey) return [];
  return Object.keys(LOCATION_DATA[countryKey] ?? {});
}

export function getCitiesForState(country: string, state: string): string[] {
  const countryKey = findMatchingKey(LOCATION_DATA, country);
  if (!countryKey) return [];
  const statesMap = LOCATION_DATA[countryKey];
  if (!statesMap) return [];
  const stateKey = findMatchingKey(statesMap, state);
  if (!stateKey) return [];
  return statesMap[stateKey] ?? [];
}
