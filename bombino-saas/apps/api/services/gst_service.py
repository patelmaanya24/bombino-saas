from decimal import Decimal
from typing import Dict, Any

def calculate_gst(
    base_amount: Decimal,
    client_state: str,
    product_type: str  # 'Roll' or 'Felt'
) -> Dict[str, Any]:
    """
    Calculate GST based on the product type and client state.
    - Roll orders: HSN 701969, base GST 18%.
    - Felt orders: HSN 5602, base GST 5%.
    - Intra-state (Gujarat): CGST = base/2, SGST = base/2, IGST = 0
    - Inter-state (all others): CGST = 0, SGST = 0, IGST = base
    """
    
    # Determine base rate and HSN
    if product_type.lower() == 'roll':
        hsn_code = '701969'
        base_rate = Decimal('0.18')
    elif product_type.lower() == 'felt':
        hsn_code = '5602'
        base_rate = Decimal('0.05')
    else:
        raise ValueError("Invalid product type. Must be 'Roll' or 'Felt'.")
        
    taxable_amount = base_amount
    total_tax = taxable_amount * base_rate
    
    cgst = Decimal('0.0')
    sgst = Decimal('0.0')
    igst = Decimal('0.0')
    
    if client_state and client_state.strip().lower() == 'gujarat':
        cgst = total_tax / 2
        sgst = total_tax / 2
    else:
        igst = total_tax
        
    grand_total = round(taxable_amount + total_tax)
    
    return {
        "hsn_code": hsn_code,
        "taxable_amount": float(taxable_amount),
        "cgst": float(cgst),
        "sgst": float(sgst),
        "igst": float(igst),
        "total_tax": float(total_tax),
        "grand_total": int(grand_total)
    }
