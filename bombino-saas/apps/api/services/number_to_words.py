def number_to_words(n: int) -> str:
    """
    Convert an integer to words using the Indian numbering system.
    Handles up to 99 Crores.
    """
    if n == 0:
        return "Zero"

    units = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
             "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
             "Seventeen", "Eighteen", "Nineteen"]
    tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]

    def convert_below_100(num):
        if num < 20:
            return units[num]
        else:
            return tens[num // 10] + (" " + units[num % 10] if num % 10 != 0 else "")

    def convert_below_1000(num):
        if num < 100:
            return convert_below_100(num)
        else:
            return units[num // 100] + " Hundred" + (" and " + convert_below_100(num % 100) if num % 100 != 0 else "")

    res = ""
    
    crores = n // 10000000
    n %= 10000000
    
    lakhs = n // 100000
    n %= 100000
    
    thousands = n // 1000
    n %= 1000
    
    hundreds = n
    
    if crores > 0:
        res += convert_below_100(crores) + " Crore "
    if lakhs > 0:
        res += convert_below_100(lakhs) + " Lakh "
    if thousands > 0:
        res += convert_below_100(thousands) + " Thousand "
    if hundreds > 0:
        res += convert_below_1000(hundreds)
        
    return res.strip() + " Only"
