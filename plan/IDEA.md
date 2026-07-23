# Telegram Price Monitoring Bot (AWS Lambda + DynamoDB + Python)

## Role

You are a senior Python architect and AWS serverless engineer.

Design and implement a production-ready Telegram bot that allows users to monitor prices of products across multiple online shops and receive notifications when prices change or products become unavailable.

---

# Business Goal

Users want to track products they plan to buy.

The system periodically checks prices in configured shops and notifies users about:

* Price decrease
* Price increase
* Product availability changes
* Product becoming unavailable / out of stock
* Newly added shop information

The application must be fully serverless and run on AWS.

---

# Core Domain

## Item

A product that a user wants to monitor.

### Example

* PlayStation 5
* iPhone 17 Pro
* Samsung Odyssey G9

### Fields

```yaml
Item:
  id
  name
  user_phone
  created_at
  updated_at
```

---

## Shop

A shop where an item can be purchased.

### Fields

```yaml
Shop:
  item_id
  shop_name
  product_url
  current_price
  availability_status
  created_at
  updated_at
```

### availability_status values

```text
IN_STOCK
OUT_OF_STOCK
UNKNOWN
```

---

## Monitoring

Monitoring is the process of:

1. Opening shop product page
2. Parsing product information
3. Reading current price
4. Reading availability
5. Comparing with stored values
6. Updating database if changed
7. Sending Telegram notification

---

# User Ownership

Each monitoring belongs to exactly one user.

Users are identified by:

```text
telegram_user_id
```

## Access Rules

* User can only see their own monitorings
* User can only modify their own monitorings
* User can only receive notifications for their own monitorings
* No cross-user access

---

# Telegram Bot Features

## Create Monitoring

### Scenario 1

User enters item name.

Example:

```text
PlayStation 5
```

Bot asks:

```text
Please provide shop links.
```

User sends one or more URLs.

Bot creates monitoring.

---

### Scenario 2

User sends a product URL.

Bot:

* Detects shop
* Extracts product name
* Searches existing monitorings

If item exists:

```text
Monitoring already exists.

Do you want to:

1. Add this shop to existing monitoring
2. Create a new monitoring
```

If item does not exist:

```text
Create new monitoring?
```

Confirmation required.

---

## View Monitorings

### Command

```text
/my_monitorings
```

Bot returns an interactive list of all active monitorings belonging to the current user.

Use Telegram Inline Keyboard buttons.

### Example

```text
Your active monitorings:

[ PlayStation 5 ]
[ iPhone 17 Pro ]
[ Samsung Odyssey G9 ]
```

Each button contains the monitoring identifier in callback data.

---

## View Single Monitoring

### Command

```text
/view
```

Show:

* Item Name
* All Shops
* Current Price
* Availability
* Last Update

---

## Update Monitoring

User selects monitoring.

Available actions:

* Add Shop
* Delete Shop
* Rename Item
* Run Monitoring Now
* Delete Monitoring

---

## Add Shop

User provides URL.

Bot:

* Validates URL
* Detects shop
* Parses item name and price
* Confirms action

---

## Delete Shop

User selects shop.

Bot asks:

```text
Are you sure?
```

Then removes shop.

---

## Rename Item

User enters new name.

Bot asks for confirmation.

---

## Delete Monitoring

Bot asks:

```text
Are you sure?
```

Deletes item and all related shops.

---

# Manual Monitoring

User can trigger monitoring for one item.

### Command

```text
/check_now
```

### Process

1. Run monitoring
2. Update DB
3. Send changes
4. Return summary

---

# Automatic Monitoring

Every day:

```text
05:00 UTC
```

EventBridge triggers scheduler Lambda.

Scheduler:

1. Loads all items
2. Sends asynchronous events
3. Invokes monitoring Lambda per item

Requirements:

* Avoid long-running Lambdas
* Monitoring must scale horizontally

---

# Notification Rules

## Price Changed

```text
PlayStation 5

Amazon

Price changed

Old: $550
New: $499
Difference: -$51
```

---

## Out Of Stock

```text
PlayStation 5

Amazon

Product is out of stock.
```

---

## Back In Stock

```text
PlayStation 5

Amazon

Product is available again.
```

---

## Shop Added

```text
New shop added:

Amazon

Current price: $499
```
