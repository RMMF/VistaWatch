
# Visa Watch

VistaWatch is a scraping application built with Flask and Python to scrape the Vista Auction website for matching keywords. Vista Auctions has a profoundly unnatural user experience when browsing, and leads the user down many rabbit holes to search for products. The VistaAuction search capabilities are also lackluster, frequently missing out items you can see exist in a particular auction. The VistaWatch App uses no API and tricky workarounds to spoof a residential IP address, to get around CF-RAY limitations - in order for it to accurately scrape auctions for matching products.
## Reference

#### Keywords

Enter keywords like so;
```ini
Tank
Propane
Grill
```

The three of these keywords are treated individually. Any item that has `tank` or `propane` in it's name will be discovered - but, we want propane tanks, not `tankard` or `tank top`. So what we can do, is instead of looking for singular words - we can make them more specific.

```ini
Propane | Tank
20lb | Tank
Grill | Propane | Tank
```

The app will now invest it's time searching for products, where each of the above 3 search terms, will return results so long as a product title contains all parts of an individual term, in any order. So; the following products could be matched:

```
Propane Tank for Grills
Tank of Propane for Grills - 20lb
Grilling Propane - 20lb Tank
```


## Badges

Add badges from somewhere like: [shields.io](https://shields.io/)

[![MIT License](https://img.shields.io/badge/License-MIT-green.svg)](https://choosealicense.com/licenses/mit/)

## Authors

- [@rmmf](https://www.github.com/rmmf)

